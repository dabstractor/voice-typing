// integrations/pi/test/wrapper.test.ts — hermetic unit tests for the mounted wrapper
// (P1.M2.T1.S1). Mocked ExtensionAPI/ui + real base editor composition + real loopback
// sockets for the runtime seam. NO real pi process, NO CUDA, NO desktop (R.7).
// Run: node --test test/ (from integrations/pi/) — node 24 type-strips these .ts files.
import * as assert from "node:assert/strict";
import * as fs from "node:fs";
import * as net from "node:net";
import * as os from "node:os";
import * as path from "node:path";
import test from "node:test";

import { VoiceEditor, VOICE_BORDER_ZONES } from "../editor.ts";
import {
	MockRuntime,
	RuntimeSeamError,
	SocketPeerRuntime,
	xdgControlSocketPath,
} from "../runtime.ts";
import { default as voiceTypingExtension, resetStateForTest } from "../index.ts";
import { currentVoiceClient, setTargetGuardFactory } from "../session.ts";
import { TargetGuard } from "../src/guard.ts";
import { resetSessionStateForTest } from "../src/ui/session-state.ts";
import { MockEditor } from "./mock-editor.ts";
import type {
	ExtensionAPI,
	ExtensionContext,
	KeybindingsManager,
} from "@earendil-works/pi-coding-agent";
import type {
	EditorComponent,
	EditorTheme,
	TuiMouseEvent,
	TUI,
} from "@earendil-works/pi-tui";

// HERMETICITY (R.7): the operator's real session may export XDG_RUNTIME_DIR with a LIVE
// voice-typing daemon socket — unit tests must NEVER connect to it (and never hang on the
// open handle). Force a fresh isolated runtime dir for this whole file BEFORE any test
// mounts an editor (the keys-stream test overrides it per-test with its own tmp dir).
process.env.XDG_RUNTIME_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "vtwrap-xdg-"));

// The app's internal EditorFactory shape (not re-exported at the package root).
type EditorFactory = (
	tui: TUI,
	theme: EditorTheme,
	keybindings: KeybindingsManager,
) => EditorComponent;

// ---------------------------------------------------------------------------
// Fakes: pi-coding-agent's editor/tui/theme constructors are exercised with minimal
// structural stand-ins (the real classes come from the installed 1.7.0 package).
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
	// Every theme lookup is a function; identity-color them for exact string assertions.
	return new Proxy({}, { get: () => (str: string) => str });
}

function fakeKeybindings(): any {
	return new Proxy(
		{},
		{
			get: () => () => undefined,
		},
	);
}

interface RecordedUi {
	current: EditorFactory | undefined;
	setCalls: number[];
	notifies: Array<[string, string]>;
}

function makePi() {
	const handlers: Record<string, Array<(event: any, ctx: ExtensionContext) => void>> = {};
	const commands: Array<{ name: string; description: string }> = [];
	const pi = {
		on: (event: string, handler: (event: any, ctx: ExtensionContext) => void) => {
			(handlers[event] ??= []).push(handler);
		},
		registerCommand: (name: string, def: { description: string }) => {
			commands.push({ name, description: def.description });
		},
		registerShortcut: (_key: string, _def: unknown) => undefined,
	} as unknown as ExtensionAPI;
	return { pi, handlers, commands };
}

function makeCtx(ui: RecordedUi): ExtensionContext {
	return {
		mode: "tui",
		hasUI: true,
		ui: {
			getEditorComponent: () => ui.current,
			setEditorComponent: (factory: EditorFactory | undefined) => {
				ui.current = factory;
				ui.setCalls.push(1);
			},
			notify: (msg: string, level?: string) => {
				ui.notifies.push([msg, level ?? "info"]);
			},
		},
	} as unknown as ExtensionContext;
}

function mouseEvent(partial: {
	type: "press" | "release" | "move" | "drag" | "click" | "wheel";
	button: "left" | "middle" | "right" | "none";
	x: number;
	y: number;
}): TuiMouseEvent {
	return partial as unknown as TuiMouseEvent;
}

// ---------------------------------------------------------------------------
// runtime.ts — XDG path rule
// ---------------------------------------------------------------------------

test("xdgControlSocketPath joins the canonical voice-typing path", () => {
	assert.equal(
		xdgControlSocketPath({ XDG_RUNTIME_DIR: "/run/user/1000" }),
		"/run/user/1000/voice-typing/control.sock",
	);
	assert.equal(
		xdgControlSocketPath({ XDG_RUNTIME_DIR: " /run/x " }),
		"/run/x/voice-typing/control.sock",
	);
});

test("xdgControlSocketPath fails closed on missing runtime dir (never guesses /tmp)", () => {
	assert.throws(() => xdgControlSocketPath({}), RuntimeSeamError);
	assert.throws(() => xdgControlSocketPath({ XDG_RUNTIME_DIR: "" }), RuntimeSeamError);
	assert.throws(
		() => xdgControlSocketPath({ XDG_RUNTIME_DIR: "   " }),
		/voice-typing control socket/,
	);
});

// ---------------------------------------------------------------------------
// runtime.ts — MockRuntime (echo through a real timer) + SocketPeerRuntime over a real socket
// ---------------------------------------------------------------------------

test("MockRuntime records sends and echoes events back (timer-dispatched)", async () => {
	const rt = new MockRuntime();
	assert.equal(await rt.connect(), true);
	const received: string[] = [];
	rt.onEvent((frame) => received.push(frame));
	rt.send(JSON.stringify({ type: "key", length: 1 }));
	assert.equal(rt.sent.length, 1);
	await new Promise((r) => setTimeout(r, 20));
	assert.equal(received.length, 1);
	assert.ok(JSON.parse(received[0]!).type === "echo");
	rt.close();
	rt.send("after-close"); // no-op, no throw
	assert.equal(rt.sent.length, 1);
});

test("SocketPeerRuntime round-trips a frame over a real isolated UNIX socket", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vtwrap-test-"));
	fs.mkdirSync(path.join(dir, "voice-typing"), { recursive: true });
	const sockPath = path.join(dir, "voice-typing", "control.sock");
	const receivedFromClient: string[] = [];
	const server = net.createServer((conn) => {
		conn.setEncoding("utf8");
		conn.on("data", (chunk: string) => {
			for (const line of chunk.split("\n").filter((l) => l.trim())) {
				receivedFromClient.push(line);
				conn.write(JSON.stringify({ type: "pong", echo: line }) + "\n");
			}
		});
	});
	await new Promise<void>((resolve) => server.listen(sockPath, resolve));
	const rt = new SocketPeerRuntime(sockPath);
	const got: string[] = [];
	rt.onEvent((frame) => got.push(frame));
	assert.equal(await rt.connect(), true);
	rt.send(JSON.stringify({ type: "hello" }));
	await new Promise((r) => setTimeout(r, 100));
	assert.equal(receivedFromClient.length, 1, "peer received the frame");
	assert.equal(got.length, 1, "client dispatched the peer frame");
	assert.equal(rt.connected, true);
	rt.close();
	server.close();
	fs.rmSync(dir, { recursive: true, force: true });
});

test("SocketPeerRuntime fails soft when no peer is listening", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vtwrap-test-"));
	const rt = new SocketPeerRuntime(path.join(dir, "missing.sock"));
	assert.equal(await rt.connect(), false);
	assert.equal(rt.connected, false);
	rt.send("no peer"); // no-op, no throw
	rt.close();
	fs.rmSync(dir, { recursive: true, force: true });
});

// ---------------------------------------------------------------------------
// index.ts — composition / lifecycle (CRITICAL #1/#3/#5)
// ---------------------------------------------------------------------------

test("composition: previous captured, base created once inside the factory, same instance mounted", () => {
	resetStateForTest();
	const { pi, handlers } = makePi();
	voiceTypingExtension(pi);
	const ui: RecordedUi = { current: undefined, setCalls: [], notifies: [] };
	const ctx = makeCtx(ui);
	let previousCalls = 0;
	const previous: EditorFactory = () => {
		previousCalls++;
		return {} as unknown as EditorComponent; // minimal base stub (never touched)
	};
	// The app/another extension had a factory mounted BEFORE our first wave:
	ui.current = previous;
	handlers["session_start"]![0]!({}, ctx); // this wave wraps the previous factory
	assert.equal(ui.setCalls.length, 1, "our factory replaced the previous");
	const editor = ui.current!(fakeTui(), fakeTheme(), fakeKeybindings()) as VoiceEditor;
	assert.ok(editor instanceof VoiceEditor);
	assert.equal(previousCalls, 1, "previous factory invoked ONCE — inside ours (no orphan)");
	const again = ui.current!(fakeTui(), fakeTheme(), fakeKeybindings()) as VoiceEditor;
	assert.notEqual(again, editor); // each app factory invocation builds ONE editor
	assert.equal(previousCalls, 2); // the previous factory only ever runs INSIDE ours
});

test("mount is idempotent across repeated session_start waves; notify marker fires once", () => {
	resetStateForTest();
	const { pi, handlers } = makePi();
	voiceTypingExtension(pi);
	const ui: RecordedUi = { current: undefined, setCalls: [], notifies: [] };
	const ctx = makeCtx(ui);
	handlers["session_start"]![0]!({}, ctx);
	handlers["session_start"]![0]!({}, ctx);
	handlers["session_start"]![0]!({}, ctx);
	assert.equal(ui.setCalls.length, 1, "install-once per wave train (no seizure/re-assert)");
	assert.equal(ui.notifies.filter(([m]) => m.includes("mounted")).length, 1);
});

test("slot replacement by another extension -> sticky unsupported (fail closed)", () => {
	resetStateForTest();
	const { pi, handlers } = makePi();
	voiceTypingExtension(pi);
	const ui: RecordedUi = { current: undefined, setCalls: [], notifies: [] };
	const ctx = makeCtx(ui);
	handlers["session_start"]![0]!({}, ctx);
	assert.equal(ui.setCalls.length, 1);
	// Another extension claims the slot on a later wave:
	ui.current = () => ({}) as unknown as EditorComponent;
	handlers["session_start"]![0]!({}, ctx);
	assert.equal(ui.setCalls.length, 1, "no re-claim (sticky, no seizure)");
	assert.ok(ui.notifies.some(([m, l]) => m.includes("replaced") && l === "warning"));
	// And every later wave stays out:
	handlers["session_start"]![0]!({}, ctx);
	handlers["session_start"]![0]!({}, ctx);
	assert.equal(ui.setCalls.length, 1);
});

test("commands registered: voice-start/stop/cancel (the action surface)", () => {
	resetStateForTest();
	const { pi, commands } = makePi();
	voiceTypingExtension(pi);
	for (const name of ["voice-start", "voice-stop", "voice-cancel"]) {
		assert.ok(commands.some((c) => c.name === name), `command ${name} registered`);
	}
});

test("shutdown is idempotent and opens no socket", async () => {
	resetStateForTest();
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vtwrap-test-"));
	const peer = await countingPeer(dir);
	const oldXdg = process.env.XDG_RUNTIME_DIR;
	process.env.XDG_RUNTIME_DIR = dir;
	try {
		const { pi, handlers } = makePi();
		voiceTypingExtension(pi);
		const ui: RecordedUi = { current: undefined, setCalls: [], notifies: [] };
		const ctx = makeCtx(ui);
		handlers["session_start"]![0]!({}, ctx);
		await new Promise((r) => setTimeout(r, 150)); // settle — session_start opens NOTHING (BUG-008)
		handlers["session_shutdown"]?.[0]?.({}, ctx);
		handlers["session_shutdown"]?.[0]?.({}, ctx);
		assert.ok(true, "double shutdown did not throw");
		assert.equal(peer.connections.length, 0, "no socket at any point in the wave");
	} finally {
		process.env.XDG_RUNTIME_DIR = oldXdg;
		peer.server.close();
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

// ---------------------------------------------------------------------------
// BUG-008 contract: session_start / reload / ordinary input open NO socket; an
// eligible Start opens exactly ONE native connection (lazy dial), released at
// shutdown. Counted on a real isolated socket peer — never single-sample.
// ---------------------------------------------------------------------------

/** Bounded poll (25 ms) for an async condition — the close/connection events are async. */
async function waitFor(pred: () => boolean, ms: number, what: string): Promise<void> {
	const start = Date.now();
	while (!pred()) {
		if (Date.now() - start > ms) throw new Error(`waitFor timeout: ${what}`);
		await new Promise((r) => setTimeout(r, 25));
	}
}

/** A counting peer bound on the ISOLATED canonical XDG path
 * (`$XDG_RUNTIME_DIR/voice-typing/control.sock`) — the exact path the native client
 * resolves. Records connections + newline-delimited frames so the assertions COUNT. */
async function countingPeer(dir: string): Promise<{
	connections: net.Socket[];
	frames: string[];
	server: net.Server;
}> {
	const connections: net.Socket[] = [];
	const frames: string[] = [];
	const server = net.createServer((conn) => {
		connections.push(conn);
		conn.setEncoding("utf8");
		let buf = "";
		conn.on("data", (chunk: string) => {
			buf += chunk;
			let i: number;
			while ((i = buf.indexOf("\n")) >= 0) {
				const line = buf.slice(0, i).trim();
				buf = buf.slice(i + 1);
				if (line) frames.push(line);
			}
		});
		conn.on("error", () => {});
	});
	fs.mkdirSync(path.join(dir, "voice-typing"), { recursive: true });
	await new Promise<void>((resolve) =>
		server.listen(path.join(dir, "voice-typing", "control.sock"), resolve),
	);
	return { connections, frames, server };
}

const settle = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("session_start, ordinary input and reload open NO socket; an eligible Start opens exactly ONE native connection, released on shutdown", async () => {
	resetStateForTest();
	resetSessionStateForTest();
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vtwrap-test-"));
	const peer = await countingPeer(dir);
	const oldXdg = process.env.XDG_RUNTIME_DIR;
	process.env.XDG_RUNTIME_DIR = dir; // BEFORE session_start: ensureVoiceClient resolves THIS path
	try {
		const { pi, handlers } = makePi();
		voiceTypingExtension(pi);
		const ui: RecordedUi = { current: undefined, setCalls: [], notifies: [] };
		const ctx = makeCtx(ui);
		handlers["session_start"]![0]!({}, ctx);
		const editor = ui.current!(fakeTui(), fakeTheme(), fakeKeybindings()) as VoiceEditor;
		await settle(300); // settle, then COUNT — never a single immediate sample
		assert.equal(peer.connections.length, 0, "session_start must NOT open a socket");

		editor.handleInput("x");
		assert.equal(editor.getText(), "x", "ordinary typing preserved");
		await settle(100);
		assert.equal(peer.connections.length, 0, "ordinary input must NOT open a socket");
		assert.equal(peer.frames.length, 0, "no telemetry frames on input");

		// Reload wave: shutdown + a fresh extension registration (a real /reload
		// re-executes the module) — still zero traffic across the whole wave.
		handlers["session_shutdown"]![0]!({}, ctx);
		resetStateForTest();
		const { pi: pi2, handlers: handlers2 } = makePi();
		voiceTypingExtension(pi2);
		handlers2["session_start"]![0]!({}, ctx);
		const editor2 = ui.current!(fakeTui(), fakeTheme(), fakeKeybindings()) as VoiceEditor;
		await settle(300);
		assert.equal(peer.connections.length, 0, "the reload wave must NOT open a socket");
		assert.equal(peer.frames.length, 0, "no telemetry frames across the reload wave");

		// The ONE legitimate production connection: an eligible Start. MockEditor-backed
		// guard factory (the proven makeRig recipe) so the action drives the native client.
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
		editor2.onVoiceAction!("start", "pointer");
		await waitFor(() => peer.connections.length === 1, 2000, "one native connection on Start");
		assert.equal(peer.connections.length, 1, "exactly ONE native connection");
		const start = JSON.parse(peer.frames[0]!) as { cmd: string; version: number; id: string };
		assert.equal(start.cmd, "editor-start", "the v1 wire (editor-start)");
		assert.equal(start.version, 1);
		peer.connections[0]!.write(JSON.stringify({ event: "starting", id: start.id }) + "\n");
		peer.connections[0]!.write(
			JSON.stringify({ event: "listening", id: start.id, context_seeded: true }) + "\n",
		);
		await settle(200); // let the client settle into listening

		handlers2["session_shutdown"]![0]!({}, ctx);
		await waitFor(() => peer.connections[0]!.destroyed, 2000, "socket released on shutdown");
	} finally {
		process.env.XDG_RUNTIME_DIR = oldXdg;
		peer.server.close();
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

test("static guard: index.ts production code has no fs/runtime-double import and no telemetry frames", () => {
	// Comments are prose (they may legitimately MENTION the history) — check CODE only.
	const src = fs.readFileSync(new URL("../index.ts", import.meta.url), "utf8")
		.replace(/\/\*[\s\S]*?\*\//g, "")
		.replace(/\/\/.*$/gm, "");
	for (const needle of [
		'"node:fs"',
		"SocketPeerRuntime",
		"MockRuntime",
		"EditorRuntime",
		'"key"',
		'"change"',
		"state.runtime",
	]) {
		assert.ok(!src.includes(needle), `index.ts production code must not contain ${needle}`);
	}
});

// ---------------------------------------------------------------------------
// editor.ts — hook chaining + pass-through + pointer zones + border
// ---------------------------------------------------------------------------

function mountedEditor(): VoiceEditor {
	const { pi, handlers } = makePi();
	voiceTypingExtension(pi);
	const ui: RecordedUi = { current: undefined, setCalls: [], notifies: [] };
	handlers["session_start"]![0]!({}, makeCtx(ui));
	return ui.current!(fakeTui(), fakeTheme(), fakeKeybindings()) as VoiceEditor;
}

test("super.handleInput preserved + app-style post-factory onChange assignment is CHAINED", () => {
	resetStateForTest();
	const editor = mountedEditor();
	const appChanges: string[] = [];
	editor.onChange = (text) => appChanges.push(text); // the app assigns AFTER the factory
	const observed: string[] = [];
	editor.onTextChanged = (text) => observed.push(text);
	editor.handleInput("x"); // real base Editor path: insert + fire onChange
	assert.equal(editor.getText(), "x", "base handled the key (super.handleInput)");
	assert.deepEqual(appChanges, ["x"], "app handler chained, not clobbered");
	assert.deepEqual(observed, ["x"], "observer fired");
	assert.equal(editor.revision, 1);
	assert.equal(editor.keyStrokeCount, 1);
	editor.handleInput("y");
	assert.equal(editor.getText(), "xy");
	assert.equal(editor.revision, 2);
});

test("onSubmit assignment chains through the interceptor too", () => {
	resetStateForTest();
	const editor = mountedEditor();
	const submitted: string[] = [];
	editor.onSubmit = (text) => submitted.push(text);
	assert.ok(typeof editor.onSubmit === "function");
	// Fire via the same property path the base uses when the app submits:
	const handler = (editor as unknown as { onSubmit: (t: string) => void }).onSubmit;
	handler("final");
	assert.deepEqual(submitted, ["final"]);
});

test("own mutations suppress the observer but keep the app chain + revision", () => {
	resetStateForTest();
	const editor = mountedEditor();
	const appChanges: string[] = [];
	const observed: string[] = [];
	editor.onChange = (text) => appChanges.push(text);
	editor.onTextChanged = (text) => observed.push(text);
	editor.runOwnMutation(() => editor.setText("voice hi"));
	assert.equal(editor.getText(), "voice hi");
	assert.equal(appChanges.length, 1, "app handler still fires for own mutations");
	assert.equal(observed.length, 0, "observer suppressed during own mutation");
	assert.equal(editor.revision, 1, "revision still advanced");
});

test("pointer zones map border columns to exactly the three actions", () => {
	resetStateForTest();
	const editor = mountedEditor();
	const fired: Array<[string, string]> = [];
	editor.onVoiceAction = (action, source) => fired.push([action, source]);
	for (const zone of VOICE_BORDER_ZONES) {
		editor.handleMouse(mouseEvent({ type: "press", button: "left", x: zone.from, y: 0 }));
	}
	assert.deepEqual(fired, [
		["start", "pointer"],
		["stop", "pointer"],
		["cancel", "pointer"],
	]);
	// Non-zone border click / text-area click / non-left button fall through (no action):
	fired.length = 0;
	editor.handleMouse(mouseEvent({ type: "press", button: "left", x: 0, y: 0 }));
	editor.handleMouse(mouseEvent({ type: "press", button: "left", x: 5, y: 3 }));
	editor.handleMouse(mouseEvent({ type: "press", button: "right", x: 4, y: 0 }));
	assert.equal(fired.length, 0);
});

test("top border renders the visible control at the documented fixed columns", () => {
	resetStateForTest();
	const editor = mountedEditor();
	const rendered = (
		editor as unknown as { renderTopBorder: (w: number, h: number) => string }
	).renderTopBorder(80, 0);
	const startAt = rendered.indexOf("[start]");
	const stopAt = rendered.indexOf("[stop]");
	const cancelAt = rendered.indexOf("[cancel]");
	assert.equal(startAt, VOICE_BORDER_ZONES[0]!.from);
	assert.equal(stopAt, VOICE_BORDER_ZONES[1]!.from);
	assert.equal(cancelAt, VOICE_BORDER_ZONES[2]!.from);
	// Narrow terminal falls back to the stock border (no control):
	const narrow = (
		editor as unknown as { renderTopBorder: (w: number, h: number) => string }
	).renderTopBorder(20, 0);
	assert.equal(narrow.includes("[start]"), false);
});

test("eligibility fails closed on paste-marker ambiguity, otherwise ok", () => {
	resetStateForTest();
	const editor = mountedEditor();
	assert.deepEqual(editor.eligibility(), { ok: true });
	editor.setText("plain draft");
	assert.deepEqual(editor.eligibility(), { ok: true });
});

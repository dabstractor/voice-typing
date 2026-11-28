// integrations/pi/test/net-transport.test.ts — the REAL transport over a REAL isolated
// UNIX socket (P1.M2.T1.S2; the PRP's Level-4 hermetic smoke).
//
// A node:net SERVER plays the peer on a tmp $XDG_RUNTIME_DIR socket: connect / one JSONL
// line out (client→peer), one JSONL line back (peer→client reassembled through the
// bytes-only FrameSplitter), bounded write, close (onClose exactly once). NO daemon, NO
// desktop (R.7). This proves the stock-runtime node:net path the lab extension uses
// (built-ins only).
// Run: cd integrations/pi && timeout 60 env XDG_RUNTIME_DIR="$(mktemp -d)" npm test -- test/net-transport.test.ts
import * as assert from "node:assert/strict";
import * as fs from "node:fs";
import * as net from "node:net";
import * as os from "node:os";
import * as path from "node:path";
import test from "node:test";

import { connectNativeSocket } from "../net-transport.ts";
import { FrameSplitter } from "../protocol.ts";

test("connectNativeSocket: connect / JSONL round-trip / bounded write / close", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vtnet-test-"));
	fs.mkdirSync(path.join(dir, "voice-typing"), { recursive: true });
	const sockPath = path.join(dir, "voice-typing", "control.sock");

	const received: string[] = [];
	const connections: net.Socket[] = [];
	const server = net.createServer((conn) => {
		connections.push(conn);
		conn.setEncoding("utf8");
		conn.on("data", (chunk: string) => {
			for (const line of chunk.split("\n").filter((l) => l.trim())) received.push(line);
		});
	});
	await new Promise<void>((resolve) => server.listen(sockPath, resolve));

	try {
		const transport = connectNativeSocket(sockPath);
		const splitter = new FrameSplitter();
		const decoded: string[] = [];
		let closed = 0;
		transport.onData((bytes) => {
			for (const frame of splitter.push(bytes).frames) {
				decoded.push(new TextDecoder().decode(frame)); // the client's decode step
			}
		});
		transport.onClose(() => {
			closed += 1;
		});

		await transport.connect(sockPath); // resolves on the real 'connect'
		assert.equal(connections.length, 1, "exactly one real connection");

		await transport.write(JSON.stringify({ cmd: "editor-start", version: 1 }) + "\n");
		let deadline = Date.now() + 3000;
		while (received.length === 0 && Date.now() < deadline) {
			await new Promise((r) => setTimeout(r, 25));
		}
		assert.deepEqual(received, ['{"cmd":"editor-start","version":1}'], "the peer got the line");

		// a REPLY from the peer round-trips back as bytes → frames:
		connections[0]!.write(JSON.stringify({ event: "starting" }) + "\n");
		deadline = Date.now() + 3000;
		while (decoded.length < 1 && Date.now() < deadline) {
			await new Promise((r) => setTimeout(r, 25));
		}
		assert.deepEqual(
			decoded,
			[JSON.stringify({ event: "starting" })],
			"peer→client bytes arrive as reassembled frames",
		);

		transport.close();
		await new Promise((r) => setTimeout(r, 100));
		assert.equal(closed, 1, "onClose exactly once (no reconnect, no re-fire)");
		assert.ok(connections[0]!.destroyed, "the peer saw the teardown");
	} finally {
		// ALWAYS release the server/tmpdir — an assertion failure must never hang the loop.
		server.close();
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

test("connectNativeSocket rejects on a missing peer (clear setup error, no guess)", async () => {
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "vtnet-miss-"));
	try {
		const missing = path.join(dir, "missing.sock");
		const transport = connectNativeSocket(missing);
		await assert.rejects(() => transport.connect(missing), "connect to nothing REJECTS — fail closed");
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
});

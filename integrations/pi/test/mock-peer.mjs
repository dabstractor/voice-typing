#!/usr/bin/env node
// integrations/pi/test/mock-peer.mjs — the SMOKE's mock peer (P1.M2.T1.S1).
//
// A real node:net UNIX-socket SERVER at the canonical XDG control-socket path. The PEER is
// mocked (no daemon, no mic, no desktop) but the transport is real: the extension's
// SocketPeerRuntime connects to THIS, frames flow both ways, and a real timer event is sent
// once per connection. Frames are newline-delimited JSON (the throwaway S1 smoke schema —
// S2 replaces it with the native session protocol).
//
// Usage: node mock-peer.mjs <socket-path> <log-file>
// Log is BOUNDED (AGENTS.md): appends stop once the file exceeds 512 KiB.
import * as fs from "node:fs";
import * as net from "node:net";
import * as path from "node:path";

const sockPath = process.argv[2];
const logPath = process.argv[3];
if (!sockPath || !logPath) {
	console.error("usage: mock-peer.mjs <socket-path> <log-file>");
	process.exit(2);
}
fs.mkdirSync(path.dirname(sockPath), { recursive: true });
try {
	fs.unlinkSync(sockPath); // stale socket from an earlier run
} catch {}

let logBytes = 0;
function log(entry) {
	try {
		const size = fs.existsSync(logPath) ? fs.statSync(logPath).size : 0;
		if (size > 512 * 1024) return; // bounded: stop appending past the cap
		const line = JSON.stringify(entry) + "\n";
		fs.appendFileSync(logPath, line);
		logBytes += line.length;
	} catch {}
}

const server = net.createServer((conn) => {
	log({ type: "peer-connect", at: Date.now() });
	conn.setEncoding("utf8");
	let buf = "";
	let timed = false;
	conn.on("data", (chunk) => {
		buf += chunk;
		let idx;
		while ((idx = buf.indexOf("\n")) >= 0) {
			const line = buf.slice(0, idx).trim();
			buf = buf.slice(idx + 1);
			if (!line) continue;
			log({ type: "peer-frame", frame: line, at: Date.now() });
			try {
				const parsed = JSON.parse(line);
				if (parsed.type === "invoke") {
					log({ type: "invoke", action: parsed.action, source: parsed.source });
				}
			} catch {}
			conn.write(JSON.stringify({ type: "pong", echo: line }) + "\n");
			if (!timed) {
				// Real timer event once per connection (proves the read/dispatch path + timers):
				timed = true;
				setTimeout(() => {
					try {
						conn.write(JSON.stringify({ type: "peer-timed-event", at: Date.now() }) + "\n");
						log({ type: "peer-timed-event", at: Date.now() }); // observable by the harness
					} catch {}
				}, 400);
			}
		}
	});
	conn.on("error", () => {});
	conn.on("close", () => log({ type: "peer-close", at: Date.now() }));
});

server.listen(sockPath, () => {
	log({ type: "peer-listening", socket: sockPath });
});

function shutdown() {
	try {
		server.close();
		fs.unlinkSync(sockPath);
	} catch {}
	process.exit(0);
}
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);

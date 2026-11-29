#!/usr/bin/env node
// tests/pi_t10c_fake_daemon.mjs — the T10c scripted native-v1 fake daemon (P1.M2.T3.S2).
//
// A node:net UNIX-socket SERVER speaking the adapter's native v1 DAEMON role (the mirror
// image of integrations/pi's client — pi README "Wire contract (v1)"): the client dials in,
// we accept ONE connection and drive a scripted session. Cloned from the SMOKE's
// integrations/pi/test/mock-peer.mjs skeleton (that file is S1's contract — never edited);
// this one speaks the REAL v1 schema so the client's splice/ACK/stop-family paths run for
// real. The runner (tests/pi_t10c_pty.py) sequences the session deterministically through a
// control file — barriers, never timed guesses.
//
// Usage: node pi_t10c_fake_daemon.mjs <socket-path> <log-path> [script-path]
//   <log-path>    JSONL, one entry per line: {"t":<monotonic ms>,"at":<epoch ms>,"dir":"c->d|d->c","msg":{...}}
//                 BOUNDED: appends stop past 512 KiB (AGENTS.md; /tmp is RAM).
//                 PRIVACY: the editor-start `context` is NEVER logged — only its BYTE LENGTH.
//   [script-path] control file (one JSON/line command, polled): {"op":"final","text":...} |
//                 {"op":"finish"} | {"op":"abort","reason":"..."} — the runner appends lines
//                 as barriers complete; the daemon processes each new line in order.
//
// Daemon-side protocol law (v1): `editor-start` → `starting` → `listening{context_seeded}`;
// ONE outstanding `final{seq,text}` at a time — the next scripted step waits for that seq's
// `applied` (a `final` written while the previous one is outstanding would be a client-side
// "unexpected final" revocation, which is exactly what the runner uses `abort` to avoid).
// `ping` → `pong` immediately (client lease = 6 s, ping every 2 s). Client `stop` →
// `finishing` → `ended{reason:"stopped",recoverable:true}` → EOF; `cancel` →
// `ended{reason:"cancelled",recoverable:false}` → EOF; `lost` →
// `ended{reason:"target_lost",recoverable:false}` → EOF. SIGTERM/SIGINT → exit 0.
import * as fs from "node:fs";
import * as net from "node:net";
import * as path from "node:path";

const sockPath = process.argv[2];
const logPath = process.argv[3];
const scriptPath = process.argv[4] ?? null;
if (!sockPath || !logPath) {
	console.error("usage: pi_t10c_fake_daemon.mjs <socket-path> <log-path> [script-path]");
	process.exit(2);
}
fs.mkdirSync(path.dirname(sockPath), { recursive: true });
try {
	fs.unlinkSync(sockPath); // stale socket from an earlier run
} catch {}

// --- bounded JSONL log (monotonic + epoch timestamps; context length only) ------------
let logBytes = 0;
const t0 = performance.now();
function log(dir, msg) {
	try {
		if (fs.existsSync(logPath) && fs.statSync(logPath).size > 512 * 1024) return;
		const line =
			JSON.stringify({ t: Math.round(performance.now() - t0), at: Date.now(), dir, msg }) + "\n";
		fs.appendFileSync(logPath, line);
		logBytes += line.length;
	} catch {}
}

// --- the scripted step queue (the runner appends; we consume in order) ----------------
const pendingSteps = []; // {op, text?, reason?}
let scriptOffset = 0;
function pollScript() {
	if (!scriptPath) return;
	try {
		const raw = fs.readFileSync(scriptPath, "utf8");
		if (raw.length <= scriptOffset) return;
		const chunk = raw.slice(scriptOffset);
		scriptOffset = raw.length;
		for (const line of chunk.split("\n")) {
			const s = line.trim();
			if (!s) continue;
			try {
				pendingSteps.push(JSON.parse(s));
				log("script", { op: JSON.parse(s).op });
			} catch (e) {
				log("script-error", { error: String(e) });
			}
		}
	} catch {
		/* no script file yet — nothing queued */
	}
}

let conn = null; // the single accepted client socket
let seq = 0;
let contextLen = 0;
let outstandingSeq = 0; // > 0 while a final awaits its applied
let closed = false;

function send(event) {
	if (conn === null || closed) {
		log("inject-error", { event, why: "connection-closed" });
		return false;
	}
	try {
		conn.write(JSON.stringify(event) + "\n");
		log("d->c", event);
		return true;
	} catch (e) {
		log("inject-error", { event, why: String(e) });
		return false;
	}
}

function endSession(reason, recoverable) {
	send({ event: "ended", id: currentId, reason, recoverable });
	closed = true;
	try {
		conn?.end();
	} catch {}
}

let currentId = null;

/** PRIVACY (AGENTS.md; research F6): the draft `context` is NEVER logged — its BYTE length
 * is logged separately on the editor-start path. Injected `final` texts stay out of the log
 * too (lengths only). The runner's assertions consume lengths, frame kinds and ORDER —
 * never draft text. */
function redact(msg) {
	if (msg && typeof msg === "object") {
		const copy = { ...msg };
		if (typeof copy.context === "string") {
			copy.context = `<redacted:${Buffer.byteLength(copy.context, "utf8")}B>`;
		}
		if (typeof copy.text === "string") {
			copy.text = `<redacted:${Buffer.byteLength(copy.text, "utf8")}B>`;
		}
		return copy;
	}
	return msg;
}

function runNextStep() {
	pollScript();
	// Queue machine: the HEAD step is examined, never dropped while waiting. A `final`
	// holds the queue until its `applied` resumes it (ONE outstanding offer, v1 law).
	while (pendingSteps.length > 0) {
		const step = pendingSteps[0];
		if (step.op === "final") {
			if (outstandingSeq > 0) return; // hold — the applied handler resumes the queue
			pendingSteps.shift();
			if (closed) {
				log("inject-error", { why: "final-after-close", text_len: step.text?.length ?? 0 });
				continue;
			}
			seq += 1;
			outstandingSeq = seq;
			send({ event: "final", id: currentId, seq, text: step.text });
			return; // wait for applied{seq}
		}
		pendingSteps.shift();
		if (step.op === "finish") {
			send({ event: "finishing", id: currentId });
			endSession("stopped", true);
			return;
		}
		if (step.op === "abort") {
			endSession(step.reason ?? "cancelled", false);
			return;
		}
	}
}

const server = net.createServer((c) => {
	log("peer-connect", { at_conns: true });
	if (conn !== null) {
		// ONE connection per runner lifetime (the runner tears us down between sessions
		// only via scenario 7's peer kill; re-Starts within a run reuse the same server).
		log("second-connection-refused", {});
		c.destroy();
		return;
	}
	conn = c;
	// Per-connection state reset: one v1 session per connection — seq restarts at 1, no
	// outstanding offer, and the closed flag from the PREVIOUS session's ended must not
	// mute this one (the runner starts several sessions against one server).
	closed = false;
	seq = 0;
	outstandingSeq = 0;
	c.setEncoding("utf8");
	let buf = "";
	c.on("data", (chunk) => {
		buf += chunk;
		let idx;
		while ((idx = buf.indexOf("\n")) >= 0) {
			const line = buf.slice(0, idx).trim();
			buf = buf.slice(idx + 1);
			if (!line) continue;
			let msg;
			try {
				msg = JSON.parse(line);
			} catch {
				log("c->d-unparsed", { line_len: line.length });
				continue;
			}
			log("c->d", redact(msg));
			switch (msg.cmd) {
				case "editor-start": {
					currentId = msg.id;
					contextLen = Buffer.byteLength(String(msg.context ?? ""), "utf8");
					log("context-len-bytes", { bytes: contextLen }); // NEVER the text itself
					send({ event: "starting", id: currentId });
					send({ event: "listening", id: currentId, context_seeded: contextLen > 0 });
					setImmediate(runNextStep);
					break;
				}
				case "applied": {
					if (outstandingSeq === msg.seq) outstandingSeq = 0;
					send({ event: "pong", id: currentId });
					setImmediate(runNextStep); // the held queue resumes after the ACK
					break;
				}
				case "ping":
					send({ event: "pong", id: currentId });
					break;
				case "stop":
					send({ event: "finishing", id: currentId });
					endSession("stopped", true);
					break;
				case "cancel":
					endSession("cancelled", false);
					break;
				case "lost":
					endSession("target_lost", false);
					break;
				default:
					log("unexpected-cmd", { cmd: msg.cmd });
			}
		}
	});
	c.on("error", () => {});
	c.on("close", () => {
		log("peer-close", {});
		conn = null;
	});
});

server.listen(sockPath, () => {
	log("peer-listening", { socket: sockPath });
	const pinger = setInterval(() => {
		pollScript();
		runNextStep(); // the queue is barrier-driven: script lines become frames here
	}, 50); // cheap control-file poll (barrier cadence)
	pinger.unref?.();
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

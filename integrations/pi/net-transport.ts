// integrations/pi/net-transport.ts — the REAL SocketLike over node:net (P1.M2.T1.S2).
//
// Connects to the owner-only daemon control socket ($XDG_RUNTIME_DIR/voice-typing/
// control.sock — resolved by S1's xdgControlSocketPath) and moves BYTES: received TCP
// chunks pass through to onData as Uint8Array; writes are UTF-8 JSONL lines (the caller
// encodes). Framing/decoding belong to the client (bytes-only FrameSplitter + strict
// TextDecoder) — this layer adds ONLY the bounded write (§4.8.1 B: at most 2 s per whole
// encoded line, the daemon's send_line_capped rule mirrored client-side).
//
// Stock non-JIT runtime gate: node:net + standard timers ONLY (Node built-ins — proven in
// the lab extension .pi/extensions/voice-editor.ts:46-48; no build step, jiti-interpretable).
import * as net from "node:net";
import type { SocketLike } from "./native-client.ts";
import { WRITE_CAP_S } from "./protocol.ts";

/** Real node:net timers (the production Clock for the write cap — tests inject their own). */
const realClock = {
	setTimeout(fn: () => void, ms: number): unknown {
		return setTimeout(fn, ms);
	},
	clearTimeout(handle: unknown): void {
		clearTimeout(handle as ReturnType<typeof setTimeout>);
	},
};

/** Connect to the daemon's control socket. A connect/setup failure REJECTS (a clear setup
 * error — fail closed; the caller decides whether to surface or ignore). Once connected,
 * a transport-level error/close fires onClose EXACTLY ONCE (the client treats it as loss —
 * never re-established). */
export function connectNativeSocket(path: string): SocketLike {
	let socket: net.Socket | null = null;
	let closedNotified = false;
	let destroyed = false;
	const dataCbs: Array<(b: Uint8Array) => void> = [];
	const closeCbs: Array<() => void> = [];

	const notifyClose = () => {
		if (closedNotified) return;
		closedNotified = true;
		for (const cb of closeCbs.splice(0)) cb();
	};

	return {
		connect(sockPath: string): Promise<void> {
			return new Promise<void>((resolve, reject) => {
				if (socket !== null) {
					resolve();
					return;
				}
				const sock = net.createConnection({ path: sockPath });
				const fail = (err: Error) => {
					sock.destroy();
					if (socket === null) reject(err); // setup failure — a named, clear error
					else notifyClose(); // mid-session failure — the client's loss path
				};
				sock.once("error", fail);
				sock.once("connect", () => {
					socket = sock;
					resolve();
				});
				// 'close' fires after 'end'/error teardown — one terminal signal either way.
				sock.on("close", () => {
					if (socket === sock) {
						socket = null;
						notifyClose();
					}
				});
				sock.on("data", (chunk: Buffer) => {
					// Copy out of node's buffer pool: onData receives a standalone Uint8Array.
					const bytes = new Uint8Array(chunk.byteLength);
					bytes.set(chunk);
					for (const cb of [...dataCbs]) cb(bytes);
				});
			});
		},

		write(line: string): Promise<void> {
			return new Promise<void>((resolve, reject) => {
				const sock = socket;
				if (sock === null || destroyed) {
					reject(new Error("socket closed"));
					return;
				}
				// Bounded write: resolve when the kernel accepts the whole line, reject past
				// the 2 s cap (a client that stops READING wedges its own side — never ours).
				const { setTimeout, clearTimeout } = realClock;
				const cap = setTimeout(() => {
					cleanup();
					reject(new Error(`write exceeded ${WRITE_CAP_S}s cap`));
				}, WRITE_CAP_S * 1000);
				const s = sock; // narrowed alias — the nested function declarations below outlive the check
				const onDrain = () => {
					cleanup();
					resolve();
				};
				const onErr = (err: Error) => {
					cleanup();
					reject(err);
				};
				function cleanup(): void {
					clearTimeout(cap);
					s.off("drain", onDrain);
					s.off("error", onErr);
					s.off("close", onCloseCap);
				}
				function onCloseCap(): void {
					cleanup();
					reject(new Error("socket closed during write"));
				}
				s.once("error", onErr);
				s.once("close", onCloseCap);
				const accepted = s.write(line, "utf8");
				if (accepted) {
					// The whole line hit the kernel buffer — the bounded write is done.
					cleanup();
					resolve();
				} else {
					sock.once("drain", onDrain);
				}
			});
		},

		onData(cb: (b: Uint8Array) => void): void {
			dataCbs.push(cb);
		},

		onClose(cb: () => void): void {
			if (closedNotified) {
				cb(); // already closed — deliver once, immediately (client may not be terminal yet)
				return;
			}
			closeCbs.push(cb);
		},

		close(): void {
			destroyed = true;
			const sock = socket;
			socket = null;
			if (sock !== null) sock.destroy();
			notifyClose(); // idempotent — local release is a terminal for the client
		},
	};
}

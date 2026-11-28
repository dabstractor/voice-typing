// integrations/pi/runtime.ts — the PUBLIC runtime seam (PRD §4.8.1 D; P1.M2.T1.S1).
//
// S1 ships: the EditorRuntime interface, the canonical XDG control-socket path rule, an
// in-memory MockRuntime (unit tests), and a minimal real-transport SocketPeerRuntime used by
// the smoke/mock-peer harness (connect/read/write/timers over a real UNIX socket — the PEER
// is mocked, the transport is not). The REAL EditorRuntime implementation + the native
// voice-typing session protocol is P1.M2.T1.S2 — this file deliberately does NOT implement
// the protocol (frames here are the throwaway smoke schema, marked as such).
//
// No resources are created at import time (nothing starts from the extension factory —
// docs/extensions.md:254; resources belong to session_start and are released in
// session_shutdown).
import * as net from "node:net";
import * as path from "node:path";

/** The daemon's canonical control socket under a session runtime dir (PRD §4.2(3) rule,
 * mirrored from voice_typing/config.py's XDG discipline): $XDG_RUNTIME_DIR/voice-typing/
 * control.sock. A missing/empty XDG_RUNTIME_DIR is a CLEAR setup error — never a guessed
 * /tmp path (fail closed, like FeedbackConfig.resolved_state_file). */
export function xdgControlSocketPath(env: NodeJS.ProcessEnv = process.env): string {
	const dir = (env.XDG_RUNTIME_DIR ?? "").trim();
	if (!dir) {
		throw new RuntimeSeamError(
			"XDG_RUNTIME_DIR is not set; cannot resolve the voice-typing control socket. " +
				"Run under a session that exports XDG_RUNTIME_DIR (systemd user sessions set it), " +
				"or set it explicitly for the lab.",
		);
	}
	return path.join(dir, "voice-typing", "control.sock");
}

export class RuntimeSeamError extends Error {}

export interface EditorRuntime {
	/** True once the transport is connected to the peer. */
	readonly connected: boolean;
	/** Connect to the peer. Resolves false on transport failure (fail-soft for S1: the
	 * editor must keep working without a peer; S2 owns hard setup errors). */
	connect(): Promise<boolean>;
	/** Send one JSON frame (newline-terminated) to the peer. No-op when disconnected. */
	send(frame: string): void;
	/** Register the event callback for frames received from the peer. */
	onEvent(cb: (frame: string) => void): void;
	/** Release the transport. Idempotent. */
	close(): void;
}

/** In-memory runtime for hermetic unit tests: records sent frames and echoes each one back
 * through a real setTimeout (exercises the event-dispatch + timer path without sockets). */
export class MockRuntime implements EditorRuntime {
	readonly sent: string[] = [];
	readonly connected = true;
	private listeners: Array<(frame: string) => void> = [];
	private closed = false;

	connect(): Promise<boolean> {
		return Promise.resolve(!this.closed);
	}

	send(frame: string): void {
		if (this.closed) return;
		this.sent.push(frame);
		setTimeout(() => {
			for (const cb of this.listeners) cb(JSON.stringify({ type: "echo", frame }));
		}, 0);
	}

	onEvent(cb: (frame: string) => void): void {
		this.listeners.push(cb);
	}

	close(): void {
		this.closed = true;
		this.listeners = [];
	}
}

/**
 * SMOKE/TEST TRANSPORT — a minimal newline-delimited JSON client over node:net.
 *
 * This exists so P1.M2.T1.S1 can prove the seam (connect/read/write/timers) against a MOCK
 * PEER over a real isolated UNIX socket. It speaks NO application protocol (frames are
 * pass-through strings). P1.M2.T1.S2 replaces this with the real EditorRuntime implementing
 * the native voice-typing session protocol — do not build on the frame shapes used here.
 */
export class SocketPeerRuntime implements EditorRuntime {
	private socket: net.Socket | null = null;
	private listeners: Array<(frame: string) => void> = [];
	private buffer = "";
	readonly socketPath: string;

	constructor(socketPath: string) {
		this.socketPath = socketPath;
	}

	get connected(): boolean {
		return this.socket !== null && !this.socket.destroyed;
	}

	connect(): Promise<boolean> {
		if (this.socket) return Promise.resolve(this.connected);
		return new Promise((resolve) => {
			const sock = net.connect({ path: this.socketPath });
			const fail = () => {
				// Fail-soft for S1: a missing/failed peer never breaks the editor.
				sock.destroy();
				if (this.socket === sock) this.socket = null;
				resolve(false);
			};
			sock.once("connect", () => {
				this.socket = sock;
				resolve(true);
			});
			sock.once("error", fail);
			sock.setEncoding("utf8");
			sock.on("data", (chunk: string) => {
				this.buffer += chunk;
				let idx: number;
				while ((idx = this.buffer.indexOf("\n")) >= 0) {
					const line = this.buffer.slice(0, idx).trim();
					this.buffer = this.buffer.slice(idx + 1);
					if (line) for (const cb of this.listeners) cb(line);
				}
			});
		});
	}

	send(frame: string): void {
		if (this.connected) this.socket?.write(frame + "\n");
	}

	onEvent(cb: (frame: string) => void): void {
		this.listeners.push(cb);
	}

	close(): void {
		const sock = this.socket;
		this.socket = null;
		this.listeners = [];
		if (sock) sock.destroy();
	}
}

// integrations/pi/native-client.ts — NativeSessionClient: the fail-closed v1 state machine
// (PRD §4.8.1 B/C; P1.M2.T1.S2).
//
// States: idle → starting → listening → finishing → ended (clean, daemon-confirmed) with
// terminal revoked (local invalidation/loss) and failed (setup reject). ONE outstanding
// offer at a time; ack(seq) — the verified-edit hook — is accepted ONLY for the outstanding
// seq (P1.M2.T1.S4 calls it AFTER a verified native edit; the client never auto-ACKs).
//
// THE STOP LAW (PRD §4.8.1 + BUG-002/P1.M3.T1.S1): `stop` is GRACEFUL — it does NOT
// disable local delivery: the outstanding offer keeps its ACK window and valid next-seq
// drain offers (incl. server-initiated `finishing`) keep surfacing while the target is
// valid — the DAEMON admits them; the client never counts. `cancel`/`lost` INVALIDATE:
// delivery disabled synchronously BEFORE the wire — also while finishing — with at most
// ONE terminal frame per session, never reopened. A stop-family intent that races the
// start is parked and applied IN ORDER after the editor-start write (never a non-start
// first frame).
//
// The FAILURE LAW (PRD §4.8.1 B/C, enforced here in code): on any malformed/unexpected
// frame, late task/EOF, lease/ACK/start timeout, or write ambiguity the client revokes
// LOCALLY FIRST (timers cleared, delivery disabled, transport closed — synchronously) and
// ends with exactly ONE visible onLoss. NO fallback of any kind — a loss is final: the session is never re-established and nothing is ever re-sent —
// an expired deadline is loss, never permission to send text anywhere else.
//
// Strict UTF-8 decoding happens HERE (this is the "handler" the bytes-only FrameSplitter
// defers to); a decode failure is a loss. Timers + transport are INJECTED (fake clock +
// fake server in tests; never real sleeps, never a real daemon — R.7).
import {
	ACK_DEADLINE_S,
	LEASE_S,
	MAX_CONTEXT_BYTES,
	PING_INTERVAL_S,
	PROTOCOL_VERSION,
	START_CAP_S,
	WRITE_CAP_S,
	type EndReason,
	type NativeErrorCode,
	FrameSplitter,
	encodeLine,
	EVENT_NAMES,
	makeSessionId,
	truncateUtf8,
	validateEvent,
	validateRequest,
} from "./protocol.ts";

/** The client's transport seam: newline-framed JSON lines over bytes (node:net via
 * net-transport.ts; faked in tests). write() is BOUNDED by the client's write cap — a
 * transport that stalls past WRITE_CAP_S is a loss (write ambiguity). */
export interface SocketLike {
	connect(path: string): Promise<void>;
	write(line: string): Promise<void>;
	onData(cb: (b: Uint8Array) => void): void;
	onClose(cb: () => void): void;
	close(): void;
}

/** Injectable clock — ALL client timers go through it (fake clock in tests). */
export interface Clock {
	now(): number;
	setTimeout(fn: () => void, ms: number): unknown;
	clearTimeout(handle: unknown): void;
}

export type ClientState =
	| "idle"
	| "starting"
	| "listening"
	| "finishing"
	| "ended"
	| "revoked"
	| "failed";

export interface ClientCallbacks {
	/** The arm committed: capture is live (the S6 indicator renders from here). */
	onListening(info: { contextSeeded: boolean; contextReason?: string }): void;
	/** ONE outstanding verified-shape final — S4 splices/verifies, then calls ack(seq).
	 * Never fired twice without an ack in between; never after cancel/lost/terminal — a
	 * graceful Stop KEEPS delivering (the daemon's drain offer surfaces here). */
	onOffer(offer: { seq: number; text: string }): void;
	/** Streaming preview (display-only; "" = nothing in flight). Never text to apply. */
	onPartial?(text: string): void;
	/** The daemon entered the drain (stop accepted; graceful wind-down). */
	onFinishing(): void;
	/** The daemon's clean `ended` (LAST event; the connection EOFs after it). */
	onEnded(end: { reason: EndReason; recoverable: boolean }): void;
	/** A LOCAL loss: revoke-locally-first has already happened (timers/delivery/transport
	 * are dead when this fires). Exactly once per client lifetime — never after ended. */
	onLoss(reason: string): void;
	/** A setup reject that is NOT a delivery loss: `busy`/`duplicate_id` reported as-is,
	 * `unsupported` for an old daemon's `unknown command` reply (never retried). */
	onRejected(code: NativeErrorCode | "unsupported"): void;
	/** Non-fatal notices (e.g. an ignored start). */
	onWarn(msg: string): void;
}

function isPlainObject(o: unknown): o is Record<string, unknown> {
	return typeof o === "object" && o !== null && !Array.isArray(o);
}

export class NativeSessionClient {
	private readonly transport: SocketLike;
	private readonly clock: Clock;
	private readonly path: string;
	private readonly cbs: ClientCallbacks;
	private readonly splitter = new FrameSplitter();
	private readonly decoder = new TextDecoder("utf-8", { fatal: true });

	private _state: ClientState = "idle";
	private _terminal = false;
	private _id = "";
	private _nextSeq = 1; // the next-expected final seq (next-expected only — never gaps)
	private _outstanding: number | null = null;
	private _deliveryDisabled = false;
	private _finishingNotified = false;
	// --- the Stop law (P1.M3.T1.S1): graceful `stop` vs local invalidation (cancel/lost) ---
	private _startFrameWritten = false; // the editor-start write resolved — the first physical frame is spent
	private _pendingStopCmd: "stop" | "cancel" | "lost" | null = null; // a stop-family intent parked pre-start
	private _escalated = false; // cancel/lost already wrote its ONE terminal frame (reset only in start())
	private readonly writeTimers = new Set<unknown>();
	private readonly timers: Record<"ping" | "lease" | "startCap" | "ack", unknown> = {
		ping: null,
		lease: null,
		startCap: null,
		ack: null,
	};

	constructor(deps: {
		transport: SocketLike;
		clock: Clock;
		path: string;
		callbacks: ClientCallbacks;
	}) {
		this.transport = deps.transport;
		this.clock = deps.clock;
		this.path = deps.path;
		this.cbs = deps.callbacks;
		this.transport.onData((bytes) => this._onData(bytes));
		this.transport.onClose(() => {
			// The daemon EOFs after `ended` (terminal already set — skipped); any OTHER
			// close is a loss (EOF mid-start, mid-listen, daemon death — never re-established).
			if (!this._terminal) this._revoke("eof");
		});
	}

	get state(): ClientState {
		return this._state;
	}

	/** THIS session's UUIDv4 id — generated BEFORE connecting; the `voicectl recover <id>`
	 * hint quotes it (the daemon retains the last finals under it for recovery). */
	get id(): string {
		return this._id;
	}

	/** Reserve the native session: connect (id generated first — a retained/active id would
	 * be rejected duplicate_id), write the v1 editor-start, arm ping/lease/start-cap.
	 * NEVER throws/rejects: every failure flows through onLoss/onRejected + state (fail
	 * closed); the promise resolves once the start sequence completes or terminates.
	 * The context is clamped to MAX_CONTEXT_BYTES code-point-safely (the §4.8.1 A seed rule).
	 * `vocabulary_profile` rides the frame ONLY when the caller set it (a non-empty string —
	 * P1.M4.T5.S2); a default (unset/empty) frame stays byte-identical to pre-§4.11. */
	async start(opts: { context: string; vocabularyProfile?: string }): Promise<void> {
		if (this._terminal || this._state !== "idle") {
			this.cbs.onWarn(
				`voice-typing: start ignored (state=${this._state}) — one session per client lifetime`,
			);
			return;
		}
		this._id = makeSessionId(); // BEFORE connecting (CRITICAL #6)
		this._state = "starting";
		this._nextSeq = 1;
		this._outstanding = null;
		this._deliveryDisabled = false;
		this._finishingNotified = false;
		this._startFrameWritten = false;
		this._pendingStopCmd = null;
		this._escalated = false;
		try {
			await this.transport.connect(this.path);
		} catch (err) {
			this._revoke(`connect:${(err as Error)?.message ?? "failed"}`);
			return;
		}
		if (this._terminal) return; // the connect raced a stop/close — already terminal
		let line: string;
		try {
			const req: Record<string, unknown> = {
				cmd: "editor-start",
				version: PROTOCOL_VERSION,
				id: this._id,
				context: truncateUtf8(opts.context, MAX_CONTEXT_BYTES),
			};
			// Neovim parity (integrations/neovim/lua/voice_typing/client.lua): emit ONLY a
			// non-empty string, appended LAST so the default frame's bytes are unchanged.
			const profile = opts.vocabularyProfile;
			if (typeof profile === "string" && profile !== "") {
				req["vocabulary_profile"] = profile;
			}
			line = encodeLine(validateRequest(req));
		} catch (err) {
			this._revoke(`encode:${(err as Error)?.message ?? "invalid"}`);
			return;
		}
		const writeErr = await this._write(line);
		if (writeErr !== null) {
			this._revoke(writeErr);
			return;
		}
		if (this._terminal) return; // raced during the write
		this._startFrameWritten = true; // editor-start is on the wire — a stop intent now follows IN ORDER
		this._armPing();
		this._armLease();
		this._armStartCap();
		// A stop-family intent parked before the start frame is applied NOW: editor-start was
		// the FIRST physical frame (the daemon classifies the owner route by frame #1 —
		// BUG-006's owner-route lock). If the session went terminal meanwhile (connect raced
		// a close, write failed), the intent is consumed with no frame.
		if (!this._terminal && this._pendingStopCmd) {
			const pending = this._pendingStopCmd;
			this._pendingStopCmd = null;
			this._sendStopCmd(pending);
		}
	}

	/** Graceful stop (PRD §4.8.1 "stop drains, retaining the editor as sink"): write `stop`
	 * and enter `finishing` WITHOUT disabling local delivery — the outstanding offer keeps
	 * its ACK window and valid next-seq drain offers (incl. server-initiated `finishing`)
	 * keep surfacing while the target stays valid (the DAEMON admits them; this client
	 * never counts). Ends with `ended{reason:"stopped"}` after the verified splice ACKs.
	 * Idempotent while finishing; a no-op when idle or terminal. */
	stop(): void {
		this._sendStopCmd("stop");
	}

	/** Cancel: disable local delivery FIRST — synchronously clearing the outstanding offer
	 * (ack() for it is dead from this instant) — then write `cancel`. Also while finishing
	 * (i.e. after a Stop): invalidation precedes the wire and writes AT MOST ONE terminal
	 * frame per session; delivery never reopens. Late finals drop. */
	cancel(): void {
		this._sendStopCmd("cancel");
	}

	/** Target lost (P1.M2.T1.S3 calls this on live-target invalidation): disable delivery
	 * locally FIRST — also while finishing (after a Stop), at most ONE terminal frame —
	 * then tell the daemon. An expired lease/lost target is LOSS, never permission to send
	 * text anywhere else. */
	lost(): void {
		this._sendStopCmd("lost");
	}

	/** THE VERIFIED-EDIT HOOK — callable ONLY by S4 after a verified native edit of THE
	 * outstanding offer. Any other seq (or a disabled/terminal session) is rejected with
	 * false and NO wire write. Never auto-ACKs; never resends (R.5 exactly-once). */
	ack(seq: number): boolean {
		if (this._terminal || this._deliveryDisabled) return false;
		if (this._outstanding === null || seq !== this._outstanding) return false;
		this._clearSlot("ack");
		this._outstanding = null;
		let line: string;
		try {
			line = encodeLine(validateRequest({ cmd: "applied", id: this._id, seq }));
		} catch {
			return false; // cannot happen for a validated seq — fail closed regardless
		}
		void this._write(line).then((err) => {
			if (err !== null && !this._terminal) this._revoke(err);
		});
		return true;
	}

	/** Local release (session_shutdown). Idempotent; terminal-safe; fires NO callback. */
	close(): void {
		if (!this._terminal) {
			this._terminal = true;
			this._state = "ended";
			this._clearAllTimers();
			this._disableDelivery();
		}
		try {
			this.transport.close();
		} catch {
			// never raise into shutdown
		}
	}

	// --- inbound: bytes → frames (bytes-only) → strict UTF-8 → JSON → v1 event ---

	private _onData(bytes: Uint8Array): void {
		if (this._terminal) return;
		const { frames, errors } = this.splitter.push(bytes);
		for (const err of errors) {
			this._revoke(`frame:${err}`); // "frame-too-large" — a protocol breach, not resync-and-hope
			return;
		}
		for (const frame of frames) {
			if (this._terminal) return;
			let text: string;
			try {
				text = this.decoder.decode(frame);
			} catch {
				this._revoke("invalid_utf8"); // strict decode is THIS layer's job (the splitter is bytes-only)
				return;
			}
			let parsed: unknown;
			try {
				parsed = JSON.parse(text);
			} catch {
				this._revoke("malformed_json");
				return;
			}
			if (!isPlainObject(parsed)) {
				this._revoke("malformed_json");
				return;
			}
			// Event frames take precedence over the generic reply path: the PRD §4.8.1 B table
			// documents the first frame as {"ok":true,"event":"starting","id":"…"} — an
			// ok-bearing STARTING event is a legal owner-channel frame (validateEvent enforces
			// ok:true when present), NOT a generic-path reply (which would revoke us).
			const isEventFrame =
				typeof parsed["event"] === "string" && EVENT_NAMES.has(parsed["event"]);
			if ("ok" in parsed && !isEventFrame) {
				this._onReply(parsed);
				if (this._terminal) return;
				continue;
			}
			let ev: Record<string, unknown>;
			try {
				ev = validateEvent(parsed);
			} catch (err) {
				this._revoke(`protocol:${(err as Error & { code?: string }).code ?? "invalid"}`);
				return;
			}
			this._dispatch(ev);
			if (this._terminal) return;
		}
	}

	/** Owner-channel replies: the daemon speaks EVENTS once editor-start is accepted — an
	 * {"ok":...} frame is either a REJECT of our start (busy / duplicate_id / old daemon's
	 * `unknown command`) or an unexpected generic-path reply (a protocol breach). */
	private _onReply(reply: Record<string, unknown>): void {
		if (this._terminal) return;
		if (reply["ok"] === true) {
			this._revoke("unexpected:ok-reply"); // never the generic request/reply loop on the owner channel
			return;
		}
		const error = typeof reply["error"] === "string" ? reply["error"] : "";
		if (error === "busy" || error === "duplicate_id") {
			this._rejectSetup(error); // reported as-is — never queued, never retried
			return;
		}
		if (error.startsWith("unknown command")) {
			this._rejectSetup("unsupported"); // an OLD daemon without native v1 — a setup error, never a second attempt
			return;
		}
		this._revoke(`reject:${error || "error"}`);
	}

	// --- the v1 event state machine ---

	private _dispatch(ev: Record<string, unknown>): void {
		if (this._terminal) return;
		if (ev["id"] !== this._id) {
			this._revoke("event:id-mismatch"); // a foreign session's frame on OUR channel
			return;
		}
		switch (ev["event"]) {
			case "starting": {
				if (this._state !== "starting") {
					this._revoke(`event:starting-in-${this._state}`);
					return;
				}
				return; // the handshake confirmation — no callback surface (S6 renders from listening)
			}
			case "listening": {
				// ALSO valid from finishing: the daemon's arm can commit BEFORE it reads our stop
				// cmd — the event races the drain. The 30 s Start budget is spent either way
				// (never a spurious cap loss mid-drain), and a graceful Stop does NOT disable
				// delivery — so re-engagement is refused EXPLICITLY here: a racing `listening`
				// clears the start cap but must NOT flip a finishing client back to Listening.
				if (this._state !== "starting" && this._state !== "finishing") {
					this._revoke(`event:listening-in-${this._state}`);
					return;
				}
				this._clearSlot("startCap");
				if (!this._deliveryDisabled && this._state !== "finishing") {
					this._state = "listening";
					const info: { contextSeeded: boolean; contextReason?: string } = {
						contextSeeded: ev["context_seeded"] as boolean,
					};
					if ("context_reason" in ev) info.contextReason = ev["context_reason"] as string;
					this.cbs.onListening(info);
				}
				return;
			}
			case "pong": {
				if (this._state !== "starting" && this._state !== "listening" && this._state !== "finishing") {
					this._revoke(`event:pong-in-${this._state}`);
					return;
				}
				this._armLease(); // the lease renews from the LAST VALID pong (§4.8.1 B)
				return;
			}
			case "partial": {
				// Streaming preview (2026-11-30): display-only, no seq, no ACK. Same state law as
				// `final`; dropped silently once delivery is disabled.
				if (this._deliveryDisabled) return;
				if (this._state !== "listening" && this._state !== "finishing") {
					this._revoke(`event:partial-in-${this._state}`);
					return;
				}
				this.cbs.onPartial?.(ev["text"] as string);
				return;
			}
			case "final": {
				// cancel/lost won — drop silently (no onOffer, ever). A graceful Stop does NOT
				// set this flag: the drain offer flows (the state gate below accepts `finishing`).
				if (this._deliveryDisabled) return;
				if (this._state !== "listening" && this._state !== "finishing") {
					this._revoke(`final:${this._state}`); // final outside Listening/Finishing
					return;
				}
				if (this._outstanding !== null) {
					this._revoke("final:overlap"); // exactly ONE outstanding offer — ever
					return;
				}
				const seq = ev["seq"] as number;
				if (seq !== this._nextSeq) {
					this._revoke("final:seq"); // next-expected only: no duplicate, skip, stale, or out-of-generation
					return;
				}
				this._outstanding = seq;
				this._nextSeq = seq + 1;
				this._setSlot("ack", ACK_DEADLINE_S * 1000, () => {
					this._revoke("ack:timeout"); // the verified-edit hook was not called in time
				});
				this.cbs.onOffer({ seq, text: ev["text"] as string });
				return;
			}
			case "finishing": {
				if (this._state !== "starting" && this._state !== "listening" && this._state !== "finishing") {
					this._revoke(`event:finishing-in-${this._state}`);
					return;
				}
				this._state = "finishing";
				if (!this._finishingNotified) {
					this._finishingNotified = true;
					this.cbs.onFinishing();
				}
				return;
			}
			case "ended": {
				// The daemon's clean terminal (LAST event; EOF follows). Exactly-once.
				this._terminal = true;
				this._state = "ended";
				this._clearAllTimers();
				this._disableDelivery();
				try {
					this.transport.close();
				} catch {
					// never raise into the event path
				}
				this.cbs.onEnded({
					reason: ev["reason"] as EndReason,
					recoverable: ev["recoverable"] as boolean,
				});
				return;
			}
			default:
				this._revoke("event:unknown"); // unreachable — validateEvent closed the set
		}
	}

	// --- stop-family: graceful `stop` keeps delivery alive; `cancel`/`lost` invalidate
	// BEFORE the wire (CRITICAL #4) and never precede the editor-start frame (a pre-start
	// intent parks and is applied in order) ---

	private _sendStopCmd(cmd: "stop" | "cancel" | "lost"): void {
		if (this._terminal) return;
		if (this._state === "idle") return; // nothing reserved — nothing to stop/cancel
		if (!this._startFrameWritten) {
			// Pre-start race: PARK the intent. editor-start is ALWAYS the first physical frame
			// (the daemon classifies the owner route by frame #1 — BUG-006's owner-route lock);
			// the intent is applied in order once the write resolves, or consumed with no
			// frame if the start failed/went terminal first.
			this._pendingStopCmd = cmd;
			return;
		}
		if (cmd === "stop") {
			if (this._state === "finishing") return; // idempotent; the offer + ACK slot SURVIVE
			// GRACEFUL: no _disableDelivery() here — the drain offer must flow (BUG-002).
			this._state = "finishing";
		} else {
			// cancel | lost: local invalidation BEFORE the wire — also while finishing (i.e.
			// after a Stop): the outstanding offer + its ACK window die synchronously.
			this._disableDelivery();
			if (this._state === "finishing" && this._escalated) return; // one terminal frame, ever
			this._escalated = true; // set on the FIRST escalation (reset only by start())
			this._state = "finishing";
		}
		let line: string;
		try {
			line = encodeLine(validateRequest({ cmd, id: this._id }));
		} catch {
			this._revoke("encode:stop-cmd"); // cannot happen — fail closed regardless
			return;
		}
		void this._write(line).then((err) => {
			if (err !== null && !this._terminal) this._revoke(err);
		});
	}

	/** Kill local delivery NOW: no onOffer fires after this, and the outstanding offer's
	 * ACK window is closed (a racing S4 ack() gets false — the edit must not be trusted). */
	private _disableDelivery(): void {
		this._deliveryDisabled = true;
		this._clearSlot("ack");
		this._outstanding = null;
	}

	// --- terminals (idempotent under racing Stop/loss/exit/EOF — first wins, exactly once) ---

	private _revoke(reason: string): void {
		if (this._terminal) return;
		this._terminal = true;
		this._state = "revoked";
		this._clearAllTimers();
		this._disableDelivery();
		try {
			this.transport.close(); // revoke LOCALLY FIRST — then the loss is visible
		} catch {
			// never raise into the failure path
		}
		this.cbs.onLoss(reason);
	}

	private _rejectSetup(code: NativeErrorCode | "unsupported"): void {
		if (this._terminal) return;
		this._terminal = true;
		this._state = "failed";
		this._clearAllTimers();
		this._disableDelivery();
		try {
			this.transport.close();
		} catch {
			// never raise into the failure path
		}
		this.cbs.onRejected(code);
	}

	// --- bounded write (2 s per WHOLE line — a stalled transport is write ambiguity) ---

	/** Resolves null when written within the cap, else the loss reason ("write:expired" /
	 * "write:error"). The CALLER revokes — write ambiguity is never ignored. */
	private _write(line: string): Promise<string | null> {
		if (this._terminal) return Promise.resolve("closed");
		return new Promise<string | null>((resolve) => {
			let settled = false;
			const capTimer = this.clock.setTimeout(() => {
				if (settled) return;
				settled = true;
				this.writeTimers.delete(capTimer);
				resolve("write:expired");
			}, WRITE_CAP_S * 1000);
			this.writeTimers.add(capTimer);
			this.transport.write(line).then(
				() => {
					if (settled) return;
					settled = true;
					this.writeTimers.delete(capTimer);
					this.clock.clearTimeout(capTimer);
					resolve(null);
				},
				() => {
					if (settled) return;
					settled = true;
					this.writeTimers.delete(capTimer);
					this.clock.clearTimeout(capTimer);
					resolve("write:error");
				},
			);
		});
	}

	// --- timers (ALL via the injected clock; ping never survives local invalidation) ---

	private _armPing(): void {
		this._setSlot("ping", PING_INTERVAL_S * 1000, () => {
			this.timers.ping = null;
			if (this._terminal) return;
			void (async () => {
				let line: string;
				try {
					line = encodeLine(validateRequest({ cmd: "ping", id: this._id }));
				} catch {
					this._revoke("encode:ping");
					return;
				}
				const err = await this._write(line);
				if (err !== null) {
					this._revoke(err);
					return;
				}
				if (!this._terminal) this._armPing(); // every 2 s while reserved — never past terminal
			})();
		});
	}

	private _armLease(): void {
		this._setSlot("lease", LEASE_S * 1000, () => {
			this._revoke("lease:timeout"); // 6 s without a VALID pong
		});
	}

	private _armStartCap(): void {
		this._setSlot("startCap", START_CAP_S * 1000, () => {
			this._revoke("start:timeout"); // 30 s without `listening`
		});
	}

	private _setSlot(name: "ping" | "lease" | "startCap" | "ack", ms: number, fn: () => void): void {
		this._clearSlot(name);
		this.timers[name] = this.clock.setTimeout(fn, ms);
	}

	private _clearSlot(name: "ping" | "lease" | "startCap" | "ack"): void {
		const handle = this.timers[name];
		if (handle !== null && handle !== undefined) {
			this.clock.clearTimeout(handle);
			this.timers[name] = null;
		}
	}

	private _clearAllTimers(): void {
		this._clearSlot("ping");
		this._clearSlot("lease");
		this._clearSlot("startCap");
		this._clearSlot("ack");
		for (const handle of this.writeTimers) this.clock.clearTimeout(handle);
		this.writeTimers.clear();
	}
}

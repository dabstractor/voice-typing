// integrations/pi/protocol.ts — the PURE native v1 protocol module (PRD §4.8.1 B; P1.M2.T1.S2).
//
// Peer: voice_typing/editor_protocol.py — the TypeScript side MUST match its validators
// exactly; tests/fixtures/editor_v1.json (101 cases; 83 applicable here) is the arbiter, so a
// cross-language divergence is a NAMED failing case, not a debugging session.
//
// Layering (deliberate, mirrors the Python module):
//   - THIS module: constants, closed-schema request/event validation, encodeLine,
//     code-point-safe truncation, and a BYTES-ONLY FrameSplitter. NO I/O, NO decoding —
//     strict UTF-8 decoding is the CLIENT's job (native-client.ts), exactly like the
//     Python docstring: "Strict UTF-8 decoding is the HANDLER's job: this module is
//     bytes-only". The frame vectors pin this: `frame.invalid-utf8` expects the raw
//     bytes `fffe7b` emitted VERBATIM.
//   - Error vocabulary of the splitter: exactly "eof" and "frame-too-large" (the Python
//     FrameError reasons).
//
// Stock non-JIT runtime gate (architecture/editor_apis.md): Node built-ins only
// (node:crypto randomUUID), plain TS, jiti-interpretable — no build step, no runtime deps.
import { randomUUID } from "node:crypto";

// --- constants (the fixture self-check pins these to tests/fixtures/editor_v1.json) ---

/** §4.8.1 B: the only protocol version; "version":2 → unsupported_version. */
export const PROTOCOL_VERSION: number = 1;
/** Per request and live event, INCLUDING the trailing newline. */
export const MAX_FRAME_BYTES: number = 32768;
/** §4.8.1 A: newest 4 KiB of pre-caret text (UTF-8 bytes, code-point aligned). */
export const MAX_CONTEXT_BYTES: number = 4096;
/** §4.8.1 B: "4 KiB UTF-8 per final". */
export const MAX_FINAL_TEXT_BYTES: number = 4096;

// Client-side timers (§4.8.1 B; seconds — the daemon peer's editor_protocol.py:454-458).
/** Client pings every 2 s while reserved (incl. load + drain). */
export const PING_INTERVAL_S = 2;
/** Owner lease: loss 6 s after the last valid pong (three missed pings). */
export const LEASE_S = 6;
/** Total Start budget incl. load/priming: loss 30 s without `listening`. */
export const START_CAP_S = 30;
/** Offer ACK deadline, measured from the offer's WRITE (the verified-edit hook). */
export const ACK_DEADLINE_S = 5;
/** Bounded write: at most 2 s per WHOLE encoded line. */
export const WRITE_CAP_S = 2;

// --- enums (closed sets; the fixture's `codes` block is the arbiter) ---

export const NATIVE_ERROR_CODES = [
	"invalid_request",
	"too_large",
	"unsupported_version",
	"busy",
	"duplicate_id",
] as const;
/** The wire error codes. ("unsupported" is a CLIENT-LOCAL verdict for an old daemon's
 * `unknown command` reply — never a wire code; see native-client.ts.) */
export type NativeErrorCode = (typeof NATIVE_ERROR_CODES)[number];

export const END_REASONS = [
	"stopped",
	"idle",
	"cancelled",
	"target_lost",
	"disconnected",
	"timeout",
	"delivery_failed",
	"load_failed",
	"shutdown",
] as const;
export type EndReason = (typeof END_REASONS)[number];

export const CONTEXT_REASONS = ["empty", "disabled", "unavailable"] as const;
export type ContextReason = (typeof CONTEXT_REASONS)[number];

/** A v1 validation failure. `code` ∈ the wire codes; `detail` names field + class, NEVER the value. */
export class ProtocolError extends Error {
	readonly code: NativeErrorCode;
	constructor(code: NativeErrorCode, detail = "") {
		super(detail === "" ? code : `${code}: ${detail}`);
		this.name = "ProtocolError";
		this.code = code;
	}
}

// --- ids (canonical lowercase RFC 4122 v4 — mirrors editor_protocol.py's UUID_V4_RE) ---

const UUID_V4_RE =
	/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

/** True iff `value` is the canonical lowercase text form of a UUIDv4 (strict; no coercion).
 * randomUUID() IS canonical v4; the regex exists for validation symmetry with the peer. */
export function isUuidV4(value: unknown): value is string {
	return typeof value === "string" && UUID_V4_RE.test(value);
}

/** A fresh canonical UUIDv4 session id (node:crypto — a Node built-in, stock-runtime safe).
 * Generate BEFORE connecting: the daemon rejects a retained/active id with duplicate_id. */
export function makeSessionId(): string {
	return randomUUID();
}

// --- size helpers (the unit of every limit is UTF-8 TEXT bytes, not .length / wire bytes) ---

const encoder = new TextEncoder();

/** UTF-8 byte length — NOT the JS string length (≠ code points ≠ bytes). */
export function utf8Len(text: string): number {
	return encoder.encode(text).length;
}

/** True if any CODE POINT is a lone (unpaired) UTF-16 surrogate — such a string cannot be
 * UTF-8 encoded (TextEncoder would silently replace it with U+FFFD; the peer REJECTS).
 * Iterating by code point: paired surrogates surface as one >0xFFFF point and never match. */
export function hasLoneSurrogates(text: string): boolean {
	for (const ch of text) {
		const cp = ch.codePointAt(0)!;
		if (cp >= 0xd800 && cp <= 0xdfff) return true;
	}
	return false;
}

/** The NEWEST ≤maxBytes of `text`, cut on a UTF-8 code-point boundary (§4.8.1 A seed rule).
 * Keeps the suffix (text nearest the caret); if the cut lands inside a multi-byte character
 * the whole partial leading sequence is dropped, so the result always decodes cleanly.
 * ≤ max → unchanged. (Mirror of editor_protocol.truncate_utf8_suffix; the `truncate`
 * vectors — incl. the 2-byte/4-byte straddle cases — pin it.) */
export function truncateUtf8(text: string, maxBytes: number): string {
	const raw = encoder.encode(text);
	if (raw.length <= maxBytes) return text;
	const cut = raw.subarray(raw.length - maxBytes);
	let k = 0;
	while (k < cut.length && (cut[k] & 0xc0) === 0x80) k += 1; // drop partial-sequence head
	return new TextDecoder("utf-8", { fatal: true }).decode(cut.subarray(k));
}

// --- closed schemas (§4.8.1 B forbids extra keys; unknown ⇒ invalid_request) ---

const REQUEST_FIELDS: Record<string, ReadonlySet<string>> = {
	"editor-start": new Set(["cmd", "version", "id", "context"]),
	ping: new Set(["cmd", "id"]),
	applied: new Set(["cmd", "id", "seq"]),
	stop: new Set(["cmd", "id"]),
	cancel: new Set(["cmd", "id"]),
	lost: new Set(["cmd", "id"]),
};
const REQUEST_CMDS = new Set(Object.keys(REQUEST_FIELDS));

/** Optional request fields: allowed by validateRequest, never required, never size-capped
 * (type-only, exactly like editor_protocol.py's _REQUEST_OPTIONAL). Only editor-start carries
 * one: `vocabulary_profile` (PRD §4.11 / P1.M4.T5.S2) — the adapter pins a personal-vocabulary
 * profile for this session; the key on ANY other cmd stays a closed-schema violation. */
const REQUEST_OPTIONAL_FIELDS: Record<string, ReadonlySet<string>> = {
	"editor-start": new Set(["vocabulary_profile"]),
};

const EVENT_FIELDS: Record<string, ReadonlySet<string>> = {
	starting: new Set(["event", "id"]),
	listening: new Set(["event", "id", "context_seeded", "context_reason"]),
	pong: new Set(["event", "id"]),
	final: new Set(["event", "id", "seq", "text"]),
	partial: new Set(["event", "id", "text"]),
	finishing: new Set(["event", "id"]),
	ended: new Set(["event", "id", "reason", "recoverable"]),
};
const EVENT_NAMES = new Set(Object.keys(EVENT_FIELDS));
export { EVENT_NAMES };

/** Optional event fields: allowed by validateEvent, never required, never emitted by the
 * daemon. PRD §4.8.1 B's wire table documents the first frame as
 * {"ok":true,"event":"starting","id":"…"}, while the shipped daemon speaks events WITHOUT
 * an `ok` key on the owner channel (its {"ok":…} frames are only the start-REJECT path),
 * so a client written straight from the PRD table would be revoked as
 * "unexpected:ok-reply". Tolerating an explicit ok:true on `starting` keeps the table and
 * the wire interoperable; every other event keeps its closed schema (issue NEW-006). */
const EVENT_OPTIONAL_FIELDS: Record<string, ReadonlySet<string>> = {
	starting: new Set(["ok"]),
};

function isPlainObject(o: unknown): o is Record<string, unknown> {
	return typeof o === "object" && o !== null && !Array.isArray(o);
}

function rejectUnknown(obj: Record<string, unknown>, allowed: ReadonlySet<string>): void {
	for (const key of Object.keys(obj)) {
		if (!allowed.has(key)) {
			throw new ProtocolError("invalid_request", `unknown field ${JSON.stringify(key)}`);
		}
	}
}

function requireId(obj: Record<string, unknown>): void {
	const value = obj["id"];
	if (typeof value !== "string" || value === "") {
		throw new ProtocolError("invalid_request", "field 'id': expected non-empty string");
	}
	if (!isUuidV4(value)) {
		throw new ProtocolError("invalid_request", "field 'id': expected canonical UUIDv4");
	}
}

/** Strict int: Number.isInteger AND not boolean (JSON true must NOT pass as a seq).
 * Note: JSON cannot distinguish 1 from 1.0 — both parse to the same JS number, so the
 * peer's `type(x) is not int` float rejection has no observable TS equivalent; the shared
 * fixture contains no such case (authored JSON serializes integers). */
function requireInt(obj: Record<string, unknown>, key: string, minimum: number): void {
	const value = obj[key];
	if (!Number.isInteger(value)) {
		throw new ProtocolError("invalid_request", `field ${JSON.stringify(key)}: expected int`);
	}
	if ((value as number) < minimum) {
		throw new ProtocolError(
			"invalid_request",
			`field ${JSON.stringify(key)}: expected int >= ${minimum}`,
		);
	}
}

function requireStr(obj: Record<string, unknown>, key: string, allowEmpty = true): void {
	const value = obj[key];
	if (typeof value !== "string") {
		throw new ProtocolError("invalid_request", `field ${JSON.stringify(key)}: expected string`);
	}
	if (hasLoneSurrogates(value)) {
		throw new ProtocolError("invalid_request", `field ${JSON.stringify(key)}: lone surrogate`);
	}
	if (!allowEmpty && value === "") {
		throw new ProtocolError(
			"invalid_request",
			`field ${JSON.stringify(key)}: expected non-empty string`,
		);
	}
}

/** Validate one editor→daemon v1 request; return it unchanged or throw ProtocolError.
 * Precedence (pinned by the vectors; MUST match the Python peer): (1) object/shape/types →
 * invalid_request, (2) version value → unsupported_version (editor-start only),
 * (3) context bytes → too_large. busy/duplicate_id are reservation-state decisions on the
 * daemon — never raised here. */
export function validateRequest(o: unknown): Record<string, unknown> {
	if (!isPlainObject(o)) {
		throw new ProtocolError("invalid_request", "expected a JSON object");
	}
	const obj = o as Record<string, unknown>;
	const cmd = obj["cmd"];
	if (typeof cmd !== "string" || !REQUEST_CMDS.has(cmd)) {
		throw new ProtocolError("invalid_request", "field 'cmd': unknown native command");
	}
	if (cmd === "editor-start") {
		const allowed = REQUEST_FIELDS[cmd];
		rejectUnknown(obj, new Set([...allowed, ...(REQUEST_OPTIONAL_FIELDS[cmd] ?? [])]));
		if (!("version" in obj)) {
			throw new ProtocolError("invalid_request", "missing field 'version'");
		}
		if (!Number.isInteger(obj["version"])) {
			throw new ProtocolError("invalid_request", "field 'version': expected int");
		}
		requireId(obj);
		requireStr(obj, "context");
		// Type-only like the Python peer (editor_protocol.py `_REQUEST_OPTIONAL`): any string,
		// "" included, no size cap; an UNKNOWN profile NAME is the daemon handshake's refusal,
		// never the codec's.
		if ("vocabulary_profile" in obj) requireStr(obj, "vocabulary_profile");
		if (obj["version"] !== PROTOCOL_VERSION) {
			throw new ProtocolError(
				"unsupported_version",
				"field 'version': unsupported protocol version",
			);
		}
		if (utf8Len(obj["context"] as string) > MAX_CONTEXT_BYTES) {
			throw new ProtocolError("too_large", "field 'context': exceeds 4 KiB UTF-8");
		}
		return obj;
	}
	rejectUnknown(obj, REQUEST_FIELDS[cmd]);
	requireId(obj);
	if (cmd === "applied") requireInt(obj, "seq", 1);
	return obj;
}

/** Validate one daemon→editor v1 event (the CLIENT validates every inbound frame here).
 * Same layer order as validateRequest; ended.reason ∈ the 9 END_REASONS; context_reason
 * present only when context_seeded === false; final.text ≤ 4 KiB UTF-8. */
export function validateEvent(o: unknown): Record<string, unknown> {
	if (!isPlainObject(o)) {
		throw new ProtocolError("invalid_request", "expected a JSON object");
	}
	const obj = o as Record<string, unknown>;
	const event = obj["event"];
	if (typeof event !== "string" || !EVENT_NAMES.has(event)) {
		throw new ProtocolError("invalid_request", "field 'event': unknown native event");
	}
	const spec = EVENT_FIELDS[event];
	const optional = EVENT_OPTIONAL_FIELDS[event] ?? new Set<string>();
	rejectUnknown(obj, new Set([...spec, ...optional]));
	for (const key of spec) {
		if (key === "context_reason" || optional.has(key)) continue; // the optional fields
		if (!(key in obj)) {
			throw new ProtocolError("invalid_request", `missing field ${JSON.stringify(key)}`);
		}
	}
	requireId(obj);
	if (event === "starting" && "ok" in obj && obj["ok"] !== true) {
		throw new ProtocolError("invalid_request", "field 'ok': expected true");
	}
	if (event === "listening") {
		if (typeof obj["context_seeded"] !== "boolean") {
			throw new ProtocolError("invalid_request", "field 'context_seeded': expected bool");
		}
		if ("context_reason" in obj) {
			if (obj["context_seeded"] !== false) {
				throw new ProtocolError(
					"invalid_request",
					"field 'context_reason': only when context_seeded is false",
				);
			}
			const reason = obj["context_reason"];
			if (
				typeof reason !== "string" ||
				!CONTEXT_REASONS.includes(reason as ContextReason)
			) {
				throw new ProtocolError(
					"invalid_request",
					"field 'context_reason': expected empty|disabled|unavailable",
				);
			}
		}
	}
	if (event === "final") {
		requireInt(obj, "seq", 1);
		requireStr(obj, "text");
		if (utf8Len(obj["text"] as string) > MAX_FINAL_TEXT_BYTES) {
			throw new ProtocolError("too_large", "field 'text': exceeds 4 KiB UTF-8");
		}
	}
	if (event === "partial") {
		// Display-only streaming hypothesis (2026-11-30): never text to apply; "" = nothing in flight.
		requireStr(obj, "text");
		if (utf8Len(obj["text"] as string) > MAX_FINAL_TEXT_BYTES) {
			throw new ProtocolError("too_large", "field 'text': exceeds 4 KiB UTF-8");
		}
	}
	if (event === "ended") {
		const reason = obj["reason"];
		if (typeof reason !== "string" || !END_REASONS.includes(reason as EndReason)) {
			throw new ProtocolError("invalid_request", "field 'reason': unknown end reason");
		}
		if (typeof obj["recoverable"] !== "boolean") {
			throw new ProtocolError("invalid_request", "field 'recoverable': expected bool");
		}
	}
	return obj;
}

/** Encode one request as ONE UTF-8 JSON line + "\n", bounded by MAX_FRAME_BYTES
 * (INCLUDING the newline — the Python encode_line rule). Returns the STRING to write;
 * throws ProtocolError("too_large") past the bound (a named local failure — the client
 * never sends a frame that would not fit the peer's reader). */
export function encodeLine(obj: unknown): string {
	const line = JSON.stringify(obj) + "\n";
	if (utf8Len(line) > MAX_FRAME_BYTES) {
		throw new ProtocolError("too_large", "encoded frame exceeds 32 KiB incl. newline");
	}
	return line;
}

// --- BYTES-ONLY framing (mirror of FrameReader; NO decoding happens here) ---

function concatBytes(a: Uint8Array, b: Uint8Array): Uint8Array {
	const out = new Uint8Array(a.length + b.length);
	out.set(a, 0);
	out.set(b, a.length);
	return out;
}

function findNewline(data: Uint8Array): number {
	for (let i = 0; i < data.length; i += 1) {
		if (data[i] === 0x0a) return i;
	}
	return -1;
}

export interface SplitResult {
	/** Complete frames, sans newline, as RAW bytes (never decoded — `frame.invalid-utf8`
	 * expects `fffe7b` to pass through verbatim). */
	readonly frames: Uint8Array[];
	/** Framing errors in order: exactly "frame-too-large" (with resync-through-newline) —
	 * "eof" is reported by close(). */
	readonly errors: string[];
}

/** Bytes-only JSONL frame splitter (the client-side FrameReader). Byte-bounded WHILE
 * reading: the 32 KiB cap applies to RAW BYTES incl. the newline — JSON.parse and UTF-8
 * decoding happen ONLY afterwards, in the client's decode step. An oversized frame is
 * skipped with ONE "frame-too-large" and the stream RESYNCS through its newline (the
 * Python _drain_runaway rule: without it, the runaway's tail would parse as a phantom
 * frame). close() always reports the terminal "eof"; a partial trailing frame is dropped
 * (never emitted). */
export class FrameSplitter {
	private buf: Uint8Array = new Uint8Array(0);
	/** Mid-runaway: discarding bytes until the next newline (the oversized frame's tail). */
	private draining = false;

	push(chunk: Uint8Array): SplitResult {
		const frames: Uint8Array[] = [];
		const errors: string[] = [];
		let data = this.buf.length > 0 ? concatBytes(this.buf, chunk) : chunk;
		this.buf = new Uint8Array(0);
		for (;;) {
			if (this.draining) {
				const nl = findNewline(data);
				if (nl < 0) return { frames, errors }; // runaway continues in a later push
				this.draining = false;
				data = data.subarray(nl + 1); // resynced: past the runaway's newline
				continue;
			}
			const nl = findNewline(data);
			if (nl >= 0) {
				const frame = data.subarray(0, nl);
				data = data.subarray(nl + 1);
				if (frame.length + 1 > MAX_FRAME_BYTES) {
					errors.push("frame-too-large"); // INCLUDING the newline, like the peer
					continue;
				}
				frames.push(new Uint8Array(frame)); // copy: `data` keeps moving underneath
				continue;
			}
			if (data.length + 1 > MAX_FRAME_BYTES) {
				// No newline yet and the NEXT byte would exceed the cap: the frame is runaway.
				// One error now; discard until the newline (same-push tail AND later pushes).
				errors.push("frame-too-large");
				this.draining = true;
				continue;
			}
			this.buf = new Uint8Array(data); // partial frame — kept for the next push
			return { frames, errors };
		}
	}

	/** The stream closed: the terminal "eof" is ALWAYS reported (the Python reader loop
	 * ends on it — with or without a partial buffer). A partial trailing frame is dropped,
	 * never emitted. */
	close(): SplitResult {
		this.buf = new Uint8Array(0);
		this.draining = false;
		return { frames: [], errors: ["eof"] };
	}
}

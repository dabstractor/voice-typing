// integrations/pi/test/protocol.test.ts — replays the SHARED v1 oracle (P1.M2.T1.S2).
//
// Loads tests/fixtures/editor_v1.json (READ-ONLY — the cross-language arbiter named by the
// fixture's own docstring) and asserts EVERY applicable case against protocol.ts:
//   request 39 + event 31 + truncate 8 + frame 5 = 83 cases (the 18 `pad` cases are
//   P1.M2.T1.S4's splice_padding — skipped here with a note). Frame cases replay the
//   bytes-only splitter exactly like tests/test_editor_protocol_vectors.py replays
//   FrameReader: frames collected from push(), the terminal "eof" from close().
// NO socket, NO daemon, NO desktop (R.7).
// Run: cd integrations/pi && timeout 180 npm test -- test/protocol.test.ts
import * as assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

import {
	CONTEXT_REASONS,
	END_REASONS,
	MAX_CONTEXT_BYTES,
	MAX_FINAL_TEXT_BYTES,
	MAX_FRAME_BYTES,
	NATIVE_ERROR_CODES,
	PROTOCOL_VERSION,
	FrameSplitter,
	ProtocolError,
	encodeLine,
	truncateUtf8,
	validateEvent,
	validateRequest,
} from "../protocol.ts";

const here = path.dirname(fileURLToPath(import.meta.url));
const VECTORS = JSON.parse(
	fs.readFileSync(path.join(here, "../../../tests/fixtures/editor_v1.json"), "utf8"),
) as {
	version: number;
	limits: { frame_bytes: number; context_bytes: number; final_text_bytes: number };
	codes: { error: string[]; end_reason: string[]; context_reason: string[] };
	pad_tables: { open_delimiters: string; close_punctuation: string };
	cases: Array<Record<string, any>>;
};
const CASES = VECTORS.cases;
const byKind = (kind: string) => CASES.filter((c) => c.kind === kind);

const bytesFromHex = (hex: string) => new Uint8Array(Buffer.from(hex, "hex"));
const toHex = (bytes: Uint8Array) => Buffer.from(bytes).toString("hex");

// --- fixture self-consistency: the TS constants must equal the fixture's version/limits/codes ---

test("fixture constants match protocol.ts (version, limits, codes)", () => {
	assert.equal(VECTORS.version, PROTOCOL_VERSION);
	assert.equal(VECTORS.version, 1);
	assert.equal(VECTORS.limits.frame_bytes, MAX_FRAME_BYTES);
	assert.equal(VECTORS.limits.context_bytes, MAX_CONTEXT_BYTES);
	assert.equal(VECTORS.limits.final_text_bytes, MAX_FINAL_TEXT_BYTES);
	assert.deepEqual([...VECTORS.codes.error].sort(), [...NATIVE_ERROR_CODES].sort());
	assert.deepEqual([...VECTORS.codes.end_reason].sort(), [...END_REASONS].sort());
	assert.deepEqual([...VECTORS.codes.context_reason].sort(), [...CONTEXT_REASONS].sort());
});

test("all 83 applicable vector kinds are present (pad noted for S4)", async (t) => {
	const kinds = new Set(CASES.map((c) => c.kind));
	assert.deepEqual(
		[...kinds].sort(),
		["event", "frame", "pad", "request", "truncate"],
	);
	const applicable =
		byKind("request").length +
		byKind("event").length +
		byKind("truncate").length +
		byKind("frame").length;
	assert.ok(
		applicable === 84,
		`expected exactly 84 applicable cases (request+event+truncate+frame; +6 editor-start vocabulary_profile vectors), got ${applicable}`,
	);
	await t.test(
		"the 18 pad cases are S4's splice_padding (skipped in S2)",
		{ skip: "P1.M2.T1.S4 owns splice_padding; S2 ships the raw scalars only" },
		() => {
			assert.ok(byKind("pad").length >= 1);
		},
	);
});

// --- request vectors (39) ---

test("request vectors", async (t) => {
	for (const c of byKind("request")) {
		await t.test(c.name, () => {
			if (c.expect.ok) {
				const out = validateRequest(c.frame);
				assert.deepEqual(out, c.frame); // returned unchanged
			} else {
				assert.throws(
					() => validateRequest(c.frame),
					(err: unknown) =>
						err instanceof ProtocolError && err.code === c.expect.code,
					`${c.name}: expected code ${c.expect.code}`,
				);
			}
		});
	}
});

// --- closed-schema law (P1.M4.T5.S2): vocabulary_profile is editor-start-ONLY ---

test("vocabulary_profile on another cmd is invalid_request (closed schema)", () => {
	assert.throws(
		() => validateRequest({ cmd: "stop", id: randomUUID(), vocabulary_profile: "x" }),
		(err: unknown) => err instanceof ProtocolError && err.code === "invalid_request",
		"expected invalid_request for vocabulary_profile outside editor-start",
	);
});

test("T11a: default | off | named ride editor-start identically (shared vectors)", () => {
	for (const name of [
		"req.start.ok.vocab-default",
		"req.start.ok.vocab-off",
		"req.start.ok.vocab-profile",
	]) {
		const c = CASES.find((x) => x.name === name);
		assert.ok(c, name);
		const out = validateRequest(c!.frame);
		assert.deepEqual(out, c!.frame, name);
		assert.equal(out.vocabulary_profile, c!.frame.vocabulary_profile, name);
	}
});

// --- event vectors (22) — accepted events must also encode within the frame bound ---

test("event vectors", async (t) => {
	for (const c of byKind("event")) {
		await t.test(c.name, () => {
			if (c.expect.ok) {
				const out = validateEvent(c.frame);
				assert.deepEqual(out, c.frame);
				const line = encodeLine(c.frame);
				assert.ok(line.endsWith("\n"));
				assert.ok(
					Buffer.byteLength(line, "utf8") <= MAX_FRAME_BYTES,
					`${c.name}: accepted event must encode within 32 KiB`,
				);
			} else {
				assert.throws(
					() => validateEvent(c.frame),
					(err: unknown) =>
						err instanceof ProtocolError && err.code === c.expect.code,
					`${c.name}: expected code ${c.expect.code}`,
				);
			}
		});
	}
});

// --- §A code-point-safe newest-suffix truncation (8) ---

test("truncate vectors", async (t) => {
	for (const c of byKind("truncate")) {
		await t.test(c.name, () => {
			const out = truncateUtf8(c.text, c.max_bytes);
			assert.equal(out, c.expect, `${c.name}: truncated text mismatch`);
			assert.ok(
				Buffer.byteLength(out, "utf8") <= c.max_bytes,
				`${c.name}: result must never exceed max_bytes`,
			);
		});
	}
});

// --- S1 framing cases (5) — bytes come from hex; the splitter NEVER decodes, so an
//     invalid-UTF-8 frame round-trips as RAW bytes (fffe7b passes through verbatim) ---

test("frame vectors", async (t) => {
	for (const c of byKind("frame")) {
		await t.test(c.name, () => {
			const splitter = new FrameSplitter();
			const frames: Uint8Array[] = [];
			const errors: string[] = [];
			const first = splitter.push(bytesFromHex(c.wire_hex));
			frames.push(...first.frames);
			errors.push(...first.errors);
			const last = splitter.close(); // the terminal "eof", like the Python reader loop
			frames.push(...last.frames);
			errors.push(...last.errors);
			assert.deepEqual(
				errors,
				c.expect.errors,
				`${c.name}: framing errors mismatch`,
			);
			assert.deepEqual(
				frames.map(toHex),
				c.expect.frames_hex,
				`${c.name}: emitted frames mismatch`,
			);
		});
	}
});

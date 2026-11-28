// integrations/pi/test/target.test.ts — the live-target checkpoint contract
// (P1.M2.T1.S3): pin+seed, 4 KiB tail truncation, context opt-out, and the
// refusal matrix. Hermetic: a plain mock editor object, NO desktop, NO socket,
// NO real pi process (R.7).
// Run: cd integrations/pi && timeout 180 npm test -- test/target.test.ts
import * as assert from "node:assert/strict";
import test from "node:test";

import { MAX_CONTEXT_BYTES, truncateUtf8 } from "../protocol.ts";
import {
	DEFAULT_TARGET_MODE,
	eligibilityOf,
	isCheckpointLive,
	pinTarget,
	readContextSeed,
	type PinTargetEditor,
	type TargetCheckpoint,
	type TargetMount,
} from "../src/target.ts";

/** A plain mock editor exposing exactly the optional surface pinTarget probes
 * (VoiceEditor satisfies this structurally). Fields are `any`-free: overrides
 * are typed per-test. */
function mkEditor(overrides: Partial<PinTargetEditor> & Record<string, unknown> = {}): PinTargetEditor {
	const lines = (overrides.__lines as string[] | undefined) ?? ["const x = 1;", "let y = ", ""];
	const caret = (overrides.__caret as { line: number; col: number } | undefined) ?? { line: 1, col: 8 };
	const expanded = (overrides.__expanded as string | undefined) ?? undefined;
	const base = {
		revision: 3,
		mode: DEFAULT_TARGET_MODE, // the wrapper's prompt editor reports no other mode
		getText: () => lines.join("\n"),
		getLines: () => lines,
		getCursor: () => caret,
		eligibility: () => ({ ok: true }),
	};
	const editor = { ...base, ...overrides } as PinTargetEditor & Record<string, unknown>;
	if (expanded !== undefined) {
		editor.getExpandedText = () => expanded;
	}
	return editor;
}

function mkMount(editor: unknown, overrides: Partial<TargetMount> = {}): TargetMount {
	return {
		instance: () => editor,
		checkMounted: () => true,
		valid: () => true,
		...overrides,
	};
}

function pin(
	editorOverrides: Partial<PinTargetEditor> & Record<string, unknown> = {},
	mountOverrides: Partial<TargetMount> = {},
	opts: { sendContext?: boolean } = {},
) {
	const editor = mkEditor(editorOverrides);
	const mount = mkMount(editor, mountOverrides);
	return { editor, mount, result: pinTarget(mount, editor, opts) };
}

// --- pin + seed ---------------------------------------------------------------

test("pin+seed: basic pre-caret suffix across lines; checkpoint fields pinned", () => {
	const { editor, result } = pin();
	assert.equal(result.ok, true);
	if (!result.ok) return;
	assert.equal(result.context, "const x = 1;\nlet y = "); // full lines before caret + caret line [0, col)
	assert.equal(result.checkpoint.editor, editor); // reference identity
	assert.equal(result.checkpoint.revision, 3);
	assert.deepEqual(result.checkpoint.caret, { line: 1, col: 8 });
	assert.equal(result.checkpoint.mode, DEFAULT_TARGET_MODE);
	assert.equal(result.checkpoint.sendContext, true);
	assert.equal(typeof result.checkpoint.sessionId, "string");
	assert.ok(result.checkpoint.sessionId.length > 0);
	assert.equal(typeof result.checkpoint.pinnedAt, "number");
});

test("seed never includes after-caret text and joins lines with \\n", () => {
	const seed = readContextSeed(
		mkEditor({ __lines: ["alpha", "beta", "gamma"], __caret: { line: 1, col: 2 } }),
		{ line: 1, col: 2 },
		{ sendContext: true },
	);
	assert.equal(seed, "alpha\nbe"); // nothing after the caret col; no trailing line
});

test("seed truncates to MAX_CONTEXT_BYTES on a code-point boundary (tail kept)", () => {
	// Build a pre-caret region larger than 4 KiB with multi-byte characters so
	// the byte cut lands inside a multi-byte sequence, plus an astral char near
	// the tail (surrogate pairs must not split — the seed must decode cleanly).
	const filler = "é".repeat(3000); // 2 bytes each → 6000 bytes
	const emoji = "🎙"; // astral: surrogate pair in UTF-16, 4 bytes in UTF-8
	const lines = [filler + emoji + " ready", ""];
	const editor = mkEditor({ __lines: lines, __caret: { line: 0, col: lines[0].length } });
	const seed = readContextSeed(editor, { line: 0, col: lines[0].length }, { sendContext: true });
	assert.ok(seed.length > 0);
	assert.ok(Buffer.byteLength(seed, "utf8") <= MAX_CONTEXT_BYTES);
	assert.equal(seed, truncateUtf8(filler + emoji + " ready", MAX_CONTEXT_BYTES)); // newest suffix, reuse protocol helper
	assert.ok(!seed.includes("\ufffd")); // decodes cleanly — no partial sequence
});

test("send_context:false seeds an empty context and STILL pins", () => {
	const { result } = pin({}, {}, { sendContext: false });
	assert.equal(result.ok, true);
	if (!result.ok) return;
	assert.equal(result.context, "");
	assert.equal(result.checkpoint.sendContext, false);
});

test("whitespace-only pre-caret region seeds an empty context (daemon: context_seeded:false)", () => {
	const seed = readContextSeed(
		mkEditor({ __lines: ["   ", "\t", ""], __caret: { line: 2, col: 0 } }),
		{ line: 2, col: 0 },
		{ sendContext: true },
	);
	assert.equal(seed, "");
});

// --- refusal matrix (fail closed; never guess) --------------------------------

test("refuse: active selection present", () => {
	const { result } = pin({ hasSelection: () => true });
	assert.deepEqual(result, { ok: false, reason: "selection_present" });
});

test("refuse: pending paste marker (expanded text differs from text)", () => {
	// NO eligibility() on this mock — exercises the raw marker/expanded probe
	// (VoiceEditor's eligibility() checks the same condition).
	const { result } = pin({ __expanded: "real pasted content", eligibility: undefined });
	assert.deepEqual(result, { ok: false, reason: "paste_marker" });
});

test("refuse: editor.eligibility() rejecting also refuses (paste-marker signal)", () => {
	const { result } = pin({ eligibility: () => ({ ok: false, reason: "paste-marker segment pending in draft" }) });
	assert.deepEqual(result, { ok: false, reason: "paste_marker" });
});

test("refuse: unsupported mode reported by the instance", () => {
	const { result } = pin({ mode: "view" });
	assert.deepEqual(result, { ok: false, reason: "unsupported_mode" });
});

test("refuse: missing getLines/getCursor ⇒ unsupported_editor (fail closed, never guess)", () => {
	const editor = { getText: () => "hi" } as unknown as PinTargetEditor;
	const result = pinTarget(mkMount(editor), editor);
	assert.deepEqual(result, { ok: false, reason: "unsupported_editor" });
	const editor2 = { getText: () => "hi", getLines: () => ["hi"] } as unknown as PinTargetEditor;
	assert.deepEqual(pinTarget(mkMount(editor2), editor2), { ok: false, reason: "unsupported_editor" });
});

test("refuse: not mounted (checkMounted false / valid false / instance mismatch)", () => {
	const a = mkEditor();
	const b = mkEditor();
	assert.deepEqual(pinTarget(mkMount(a, { checkMounted: () => false }), a), { ok: false, reason: "not_mounted" });
	assert.deepEqual(pinTarget(mkMount(a, { valid: () => false }), a), { ok: false, reason: "not_mounted" });
	// a DIFFERENT editor instance than the mounted one is not the target
	assert.deepEqual(pinTarget(mkMount(b), a), { ok: false, reason: "not_mounted" });
});

test("refuse: caret coordinates outside the lines snapshot (ambiguous geometry)", () => {
	const { result } = pin({ __caret: { line: 9, col: 0 } });
	assert.deepEqual(result, { ok: false, reason: "unsupported" });
	const { result: r2 } = pin({ __caret: { line: 0, col: 999 } });
	assert.deepEqual(r2, { ok: false, reason: "unsupported" });
});

// --- eligibilityOf (pure) ------------------------------------------------------

test("eligibilityOf: precedence — unmounted beats primitives beats paste beats selection beats mode", () => {
	const allBad = {
		mounted: false,
		hasPrimitives: false,
		hasSelection: true,
		hasPasteMarker: true,
		mode: "view",
	};
	assert.deepEqual(eligibilityOf(allBad), { ok: false, reason: "not_mounted" });
	assert.deepEqual(
		eligibilityOf({ ...allBad, mounted: true }),
		{ ok: false, reason: "unsupported_editor" },
	);
	assert.deepEqual(
		eligibilityOf({ ...allBad, mounted: true, hasPrimitives: true }),
		{ ok: false, reason: "paste_marker" },
	);
	assert.deepEqual(
		eligibilityOf({ ...allBad, mounted: true, hasPrimitives: true, hasPasteMarker: false }),
		{ ok: false, reason: "selection_present" },
	);
	assert.deepEqual(
		eligibilityOf({ ...allBad, mounted: true, hasPrimitives: true, hasPasteMarker: false, hasSelection: false }),
		{ ok: false, reason: "unsupported_mode" },
	);
	assert.deepEqual(
		eligibilityOf({
			mounted: true,
			hasPrimitives: true,
			hasPasteMarker: false,
			hasSelection: false,
			mode: DEFAULT_TARGET_MODE,
		}),
		{ ok: true },
	);
});

// --- isCheckpointLive (the sticky CHECK — never a re-snapshot to heal) --------

test("isCheckpointLive: reference identity, revision, caret, mode, paste, selection", () => {
	const { editor, result } = pin();
	assert.equal(result.ok, true);
	const cp = (result as { ok: true; checkpoint: TargetCheckpoint }).checkpoint;
	assert.equal(isCheckpointLive(editor, cp), true);
	// a DIFFERENT instance (replacement) is not live
	assert.equal(isCheckpointLive(mkEditor(), cp), false);
	// revision advanced (any change event, incl. own mutations)
	assert.equal(isCheckpointLive({ ...editor, revision: 4 }, cp), false);
	// caret moved
	assert.equal(isCheckpointLive(mkEditor({ __caret: { line: 2, col: 0 } }), cp), false);
	// mode changed
	assert.equal(isCheckpointLive({ ...editor, mode: "view" }, cp), false);
	// paste marker appeared
	assert.equal(isCheckpointLive({ ...editor, eligibility: () => ({ ok: false }) }, cp), false);
	// selection appeared
	assert.equal(isCheckpointLive({ ...editor, hasSelection: () => true }, cp), false);
});

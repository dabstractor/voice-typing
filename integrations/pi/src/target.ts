// integrations/pi/src/target.ts — the live-target checkpoint (P1.M2.T1.S3).
//
// At an explicit Start, pin the ACTUAL editor target in ONE synchronous turn:
// identity (reference), revision (the wrapper's change counter), caret, and
// supported mode — and derive the §4.8.1 A context seed: the newest ≤ 4 KiB
// pre-caret UTF-8 suffix across lines, or "" (send_context opt-out /
// whitespace-only draft). Ineligible targets REFUSE Start with one concise
// reason; there is no global-delivery fallback (fail closed).
//
// COORDINATES (editor_apis.md): getCursor().col is UTF-16 code units; the
// suffix is built from getLines() joined with "\n" plus the caret line's
// [0, col) slice — NEVER from getExpandedText() (it is not an offset space;
// it is used ONLY as a paste-marker eligibility signal). The seed never
// includes selection/after-caret text, history, or terminal output; nothing
// is mutated to gather it; the seed is never logged.
import { randomUUID } from "node:crypto";

import { MAX_CONTEXT_BYTES, truncateUtf8 } from "../protocol.ts";

/** The editor mode this integration pins: Pi's prompt editor. An instance that
 * explicitly reports a different `mode` string refuses Start (unsupported_mode). */
export const DEFAULT_TARGET_MODE = "prompt";

/** The supported editor modes (S3 pins the prompt editor; S5 may extend). */
export const SUPPORTED_MODES: readonly string[] = [DEFAULT_TARGET_MODE];

/** Why a Start was refused (one concise visible reason; never a fallback). */
export type RefusalReason =
	| "paste_marker"
	| "selection_present"
	| "unsupported_mode"
	| "unsupported_editor"
	| "not_mounted"
	| "unsupported";

/** Why a pinned target stopped being live. Every reason is sticky (see
 * TargetGuard): the checkpoint never comes back; only a new explicit Start
 * re-pins. The last three are S4's splice outcomes (P1.M2.T1.S4, additive —
 * no S3 behavior change): an unsplicable offer or an unverified splice
 * revokes, never compensates. */
export type RevocationReason =
	| "user_input"
	| "edit"
	| "edit_and_return"
	| "caret_move"
	| "paste"
	| "submit"
	| "selection"
	| "external_action"
	| "replaced"
	| "mode_change"
	| "shutdown"
	| "client_lost"
	| "not_insertable"
	| "caret_out_of_range"
	| "uncertain";

/** The pinned target. `editor` is compared by REFERENCE identity to the live
 * instance; `revision` is the wrapper's change counter at pin time (advanced
 * only by a re-pin — S4's own verified edit re-pins once). `sessionId` is the
 * LOCAL checkpoint id (fresh per pin); the daemon session id is a separate
 * concept created by client.start(). */
export interface TargetCheckpoint {
	sessionId: string;
	editor: object; // reference identity of the pinned instance
	revision: number;
	caret: { line: number; col: number };
	mode: string;
	sendContext: boolean;
	pinnedAt: number;
}

/** pinTarget's result: a checkpoint + seed, or ONE refusal reason. On refusal
 * the caller must surface the reason visibly and NEVER write to the socket. */
export type PinResult =
	| { ok: true; checkpoint: TargetCheckpoint; context: string }
	| { ok: false; reason: RefusalReason };

/** The mount adapter (index.ts adapts the module-level mount state): who is
 * the live instance, is it still THE mounted editor, and is the mount still
 * valid (sticky — another extension's replacement never un-fails). */
export interface TargetMount {
	instance(): unknown;
	checkMounted(): boolean;
	valid(): boolean;
}

/** The editor surface pinTarget/guard consume (structural; VoiceEditor
 * satisfies it). getLines/getCursor are probed as functions — absent or
 * non-function ⇒ `unsupported_editor` (fail closed, never guess). */
export interface PinTargetEditor {
	getText(): string;
	getLines?(): string[];
	getCursor?(): { line: number; col: number };
	/** Paste-marker eligibility signal ONLY (never an offset space). */
	getExpandedText?(): string;
	/** S1's eligibility() — paste-marker segment detection. */
	eligibility?(): { ok: boolean; reason?: string };
	/** OPTIONAL selection probe; true (when exposed) ⇒ selection_present. */
	hasSelection?(): boolean;
	/** Optional mode reported by the instance; defaults to DEFAULT_TARGET_MODE. */
	mode?: unknown;
	/** The wrapper's change counter (bumped by every change event). */
	revision?: number;
}

/** Pure eligibility facts → refusal. Precedence: mount → primitives → paste
 * marker → selection → mode (the cheapest, most-structural checks first). */
export interface TargetFacts {
	mounted: boolean;
	hasPrimitives: boolean;
	hasSelection: boolean;
	hasPasteMarker: boolean;
	mode: string;
}

/** Pure eligibility decision (unit-tested matrix). */
export function eligibilityOf(facts: TargetFacts): { ok: true } | { ok: false; reason: RefusalReason } {
	if (!facts.mounted) return { ok: false, reason: "not_mounted" };
	if (!facts.hasPrimitives) return { ok: false, reason: "unsupported_editor" };
	if (facts.hasPasteMarker) return { ok: false, reason: "paste_marker" };
	if (facts.hasSelection) return { ok: false, reason: "selection_present" };
	if (!SUPPORTED_MODES.includes(facts.mode)) return { ok: false, reason: "unsupported_mode" };
	return { ok: true };
}

/** True when the draft holds an ambiguous paste segment (S1's eligibility()
 * when exposed, else the raw marker/expanded-text signal). */
export function hasPasteMarker(editor: PinTargetEditor): boolean {
	if (typeof editor.eligibility === "function") {
		return !editor.eligibility().ok;
	}
	const text = editor.getText();
	if (text.includes("\u2400")) return true;
	const expanded = editor.getExpandedText?.();
	return typeof expanded === "string" && expanded !== text;
}

/** The mode the instance reports (explicit string, else the prompt editor). */
export function reportedMode(editor: PinTargetEditor): string {
	return typeof editor.mode === "string" ? editor.mode : DEFAULT_TARGET_MODE;
}

/** Gather the pure eligibility facts from a mount+editor pair (one turn). */
export function gatherFacts(mount: TargetMount, editor: PinTargetEditor): TargetFacts {
	return {
		mounted: mount.checkMounted() && mount.valid() && mount.instance() === editor,
		hasPrimitives:
			typeof editor.getLines === "function" && typeof editor.getCursor === "function",
		hasSelection: editor.hasSelection?.() === true,
		hasPasteMarker: hasPasteMarker(editor),
		mode: reportedMode(editor),
	};
}

/** The §4.8.1 A seed: the newest ≤ maxBytes UTF-8 suffix of the pre-caret
 * text, across lines, cut on a code-point boundary (protocol.truncateUtf8).
 * `sendContext:false` and whitespace-only drafts seed "" (the daemon then
 * reports context_seeded:false). Bounds-checked; ambiguous geometry seeds ""
 * via the caller's refusal (unsupported). NEVER reads selection/after-caret
 * text/history; never mutates; never logged. */
export function readContextSeed(
	editor: PinTargetEditor,
	caret: { line: number; col: number },
	opts: { sendContext?: boolean; maxBytes?: number } = {},
): string {
	if (opts.sendContext === false) return "";
	const lines = editor.getLines?.();
	if (!Array.isArray(lines)) return "";
	if (
		!Number.isInteger(caret.line) ||
		!Number.isInteger(caret.col) ||
		caret.line < 0 ||
		caret.line >= lines.length
	) {
		return "";
	}
	const caretLine = lines[caret.line];
	if (typeof caretLine !== "string" || caret.col < 0 || caret.col > caretLine.length) {
		return "";
	}
	// Full lines before the caret + the caret line's [0, col) — joined with "\n"
	// (research §3 coordinates). Never getExpandedText(); never after-caret text.
	const pre = [...lines.slice(0, caret.line), caretLine.slice(0, caret.col)].join("\n");
	if (pre.trim() === "") return ""; // whitespace-only ⇒ unseeded (valid)
	return truncateUtf8(pre, opts.maxBytes ?? MAX_CONTEXT_BYTES);
}

/** Pin the live target in ONE synchronous turn (identity + revision + caret +
 * mode + seed). Refuses with exactly one reason on any ineligible fact; the
 * caller surfaces it visibly and never writes to the socket. */
export function pinTarget(
	mount: TargetMount,
	editor: PinTargetEditor,
	opts: {
		sendContext?: boolean;
		supportedModes?: readonly string[];
		now?: () => number;
		sessionId?: string;
	} = {},
): PinResult {
	const facts = gatherFacts(mount, editor);
	if (!facts.mounted) return { ok: false, reason: "not_mounted" };
	if (!facts.hasPrimitives) return { ok: false, reason: "unsupported_editor" };
	if (facts.hasPasteMarker) return { ok: false, reason: "paste_marker" };
	if (facts.hasSelection) return { ok: false, reason: "selection_present" };
	const modes = opts.supportedModes ?? SUPPORTED_MODES;
	if (!modes.includes(facts.mode)) return { ok: false, reason: "unsupported_mode" };
	const caret = editor.getCursor?.();
	const lines = editor.getLines?.();
	if (
		!caret ||
		!Array.isArray(lines) ||
		!Number.isInteger(caret.line) ||
		!Number.isInteger(caret.col) ||
		caret.line < 0 ||
		caret.line >= lines.length ||
		typeof lines[caret.line] !== "string" ||
		caret.col < 0 ||
		caret.col > (lines[caret.line] as string).length
	) {
		// Ambiguous caret geometry against the snapshot — refuse, never guess.
		return { ok: false, reason: "unsupported" };
	}
	const sendContext = opts.sendContext !== false;
	const context = readContextSeed(editor, caret, { sendContext });
	return {
		ok: true,
		context,
		checkpoint: {
			sessionId: opts.sessionId ?? randomUUID(),
			editor: mount.instance() as object,
			revision: typeof editor.revision === "number" ? editor.revision : 0,
			caret: { line: caret.line, col: caret.col },
			mode: facts.mode,
			sendContext,
			pinnedAt: (opts.now ?? Date.now)(),
		},
	};
}

/** The sticky liveness CHECK (guard observations + S4's pre-splice recheck).
 * This is a check, never a healing re-snapshot: false ⇒ the caller revokes;
 * nothing here ever refreshes a checkpoint (CRITICAL #3). */
export function isCheckpointLive(editor: PinTargetEditor, cp: TargetCheckpoint): boolean {
	if (editor !== cp.editor) return false; // replacement — reference identity
	if (typeof editor.revision === "number" && editor.revision !== cp.revision) return false;
	const caret = editor.getCursor?.();
	if (
		!caret ||
		caret.line !== cp.caret.line ||
		caret.col !== cp.caret.col
	) {
		return false;
	}
	if (reportedMode(editor) !== cp.mode) return false;
	if (hasPasteMarker(editor)) return false;
	if (editor.hasSelection?.() === true) return false;
	return true;
}

/** One concise human-visible refusal line (no seed content, ever). */
export function describeRefusal(reason: RefusalReason): string {
	switch (reason) {
		case "paste_marker":
			return "the draft holds an unexpanded paste segment";
		case "selection_present":
			return "the draft has an active selection";
		case "unsupported_mode":
			return "the editor is in an unsupported mode";
		case "unsupported_editor":
			return "the editor does not expose getLines/getCursor";
		case "not_mounted":
			return "no mounted editor target";
		case "unsupported":
			return "the target state is ambiguous";
	}
}

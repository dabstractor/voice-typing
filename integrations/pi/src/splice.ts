// integrations/pi/src/splice.ts — the verified splice (P1.M2.T1.S4).
//
// Turns ONE onOffer final into ONE undoable, verified edit (editor_apis.md § Pi,
// PRD §4.8.1 C): re-check the pinned checkpoint (S3) in the SAME synchronous UI
// turn, compute §C padding from the adjacent Unicode scalars, make EXACTLY ONE
// insertTextAtCursor call (one undo snapshot), verify the ENTIRE resulting text
// and caret by read-back, advance the checkpoint ONCE, refresh rendering, and
// only then ack(seq) — ack is LAST and exactly once.
//
// THE LAWS this module implements (all test-pinned in test/splice.test.ts):
//   - ORDER: assertLive → plan/refuse → ONE insert → read-back verify → re-pin
//     once → end own-mutation → requestRender → ack. Never acked before verify.
//   - REFUSE BEFORE MUTATION: payloads the primitive cannot insert byte-exactly
//     (C0/C1 controls incl. CR/LF/TAB, U+2028/2029, lone surrogates) or a caret
//     that addresses no existing line/col produce ZERO editor calls; the offer
//     is lost()ed, never acked, and the payload is NEVER cleaned up adapter-side
//     (that would be neighbour replacement by another name).
//   - NO REPLAY: any mismatch, exception or ack refusal revokes — no second
//     attempt, no whole-buffer rewrite, no simulated paste, no compensating
//     rewrite, no undo. The text stays as-is; the daemon retains recoverable
//     recognition and the operator recovers via `voicectl recover`.
//   - READ-BACK IS THE ONLY TRUTH: a thrown mutation whose read-back EXACTLY
//     matches the prediction is applied (acked); a successful call whose
//     read-back differs is uncertainty. Comparisons are code-point exact —
//     never NFC/NFD-folded, never case-folded; carets compare in UTF-16 units.
//   - ONE UNDO STEP: exactly one insertTextAtCursor per final (atomic for undo).
//     Whole-buffer setters are forbidden on this path; the test fixture makes
//     them throw.
import type { TargetCheckpoint, TargetGuard } from "./guard.ts";

/** How a final offer ended up. `applied` means the ENTIRE predicted text and
 * caret were verified by read-back and acked; everything else either never
 * touched the editor (revoked/zero_diff/refused) or stopped delivery on
 * uncertainty (no ack — the daemon keeps the recoverable recognition). */
export type SpliceOutcome =
	| { kind: "applied"; seq: number; caret: { line: number; col: number } }
	| { kind: "zero_diff"; seq: number } // empty text: no edit, acked
	| { kind: "refused"; seq: number; reason: RefusalReason } // BEFORE mutation; lost()
	| { kind: "uncertain"; seq: number; reason: string } // revoke, no ack, no retry
	| { kind: "revoked"; seq: number }; // checkpoint not live at offer time

/** Why an offer was refused BEFORE any mutation (one concise reason). */
export type RefusalReason = "not_insertable" | "caret_out_of_range" | "re_pin_failed";

/** The editor surface the splice mutates and verifies (structural: the
 * mounted VoiceEditor and the test MockEditor both satisfy it). */
export interface SpliceEditor {
	getLines(): string[];
	getCursor(): { line: number; col: number };
	insertTextAtCursor(text: string): void;
}

/** Side channels for one splice turn. `ack` is S2's verified-edit hook
 * (NativeSessionClient.ack) — S3's guard owns liveness but not the wire, so
 * the caller binds the live client here. */
export interface SpliceDeps {
	/** pi-tui's non-force render refresh — called once, BEFORE ack. */
	requestRender(): void;
	/** ONE concise visible warning per refused/uncertain/ack-refused outcome. */
	warn(msg: string): void;
	/** THE verified-edit hook: accepted ONLY for the outstanding seq; false
	 * ⇒ warn + revoke (never a second ack — R.5 exactly-once). */
	ack(seq: number): boolean;
}

/** UTF-16 code-unit length (the editor caret's coordinate space — seam proof
 * #2). Every predicted caret is computed in these units. */
export function utf16Len(s: string): number {
	return s.length;
}

/** True when insertTextAtCursor can land `text` BYTE-EXACTLY. False for any
 * code point the editor normalizes or splits on — C0 controls (incl. CR, LF,
 * TAB), DEL + C1 controls (U+007F–U+009F), U+2028/2029 line separators, or a
 * lone surrogate — so an exact landing is impossible and the offer is refused
 * BEFORE any mutation. Never folds NFC/NFD anywhere: comparisons are
 * code-point exact. */
export function isInsertableExactly(text: string): boolean {
	for (const ch of Array.from(text)) {
		const cp = ch.codePointAt(0) as number;
		if (cp <= 0x1f) return false; // C0 (CR/LF/TAB included)
		if (cp >= 0x7f && cp <= 0x9f) return false; // DEL + C1
		if (cp === 0x2028 || cp === 0x2029) return false; // line/para separators
		if (cp >= 0xd800 && cp <= 0xdfff) return false; // lone surrogate
	}
	return true;
}

/** Python str.isspace per CODE POINT: Unicode White_Space PLUS U+001C–U+001F.
 * Never `/\s/` (it wrongly includes U+FEFF and misses U+001C–001F); never
 * UTF-16 units (a surrogate half is not a character). */
function isSpaceCp(cp: number, ch: string): boolean {
	return (cp >= 0x1c && cp <= 0x1f) || /\p{White_Space}/u.test(ch);
}

/** §4.8.1 C padding — the code-point mirror of
 * voice_typing/editor_protocol.py:splice_padding (the shared fixture
 * tests/fixtures/editor_v1.json is the oracle). `before` is the FULL pre-caret
 * text (lines joined with "\n"), `after` the full post-caret text. One ASCII
 * space where the inserted text would touch the neighbour text, unless the
 * neighbour is whitespace, `before` ends with an opening delimiter "([{"
 * (left), `after` starts with closing punctuation ")]},.!?;:" (right), or the
 * text is empty (no pads at all). Pure over code points — no normalization. */
export function splicePadding(before: string, text: string, after: string): [string, string] {
	if (text === "") return ["", ""];
	const b = Array.from(before);
	const a = Array.from(after);
	let left = "";
	if (b.length > 0) {
		const last = b[b.length - 1] as string;
		const cp = last.codePointAt(0) as number;
		if (!isSpaceCp(cp, last) && !"([{".includes(last)) left = " ";
	}
	let right = "";
	if (a.length > 0) {
		const first = a[0] as string;
		const cp = first.codePointAt(0) as number;
		if (!isSpaceCp(cp, first) && !")]},.!?;:".includes(first)) right = " ";
	}
	return [left, right];
}

/** What one splice will do: the exact payload, the ENTIRE predicted buffer
 * text, and the predicted caret (UTF-16 units). The prediction is what the
 * read-back must reproduce exactly — nothing less verifies. */
export type SplicePlan =
	| {
			ok: true;
			payload: string; // left_pad + text + right_pad — the ONE inserted string
			predictedText: string; // getLines().join("\n") after the insert
			predictedLine: string; // prefix + payload + suffix (neighbours preserved)
			prefix: string; // pre-caret text on the caret line (must be preserved)
			suffix: string; // post-caret text on the caret line (must be preserved)
			caret: { line: number; col: number }; // end-of-insert, UTF-16 units
	  }
	| { ok: false; reason: RefusalReason };

/** Plan the splice against the CURRENT draft: the caret must address an
 * existing line/col (else `caret_out_of_range` — refuse, never guess); the
 * payload is inserted at the caret and the line count never changes. */
export function planSplice(
	lines: string[],
	caret: { line: number; col: number },
	text: string,
): SplicePlan {
	const line =
		Number.isInteger(caret.line) && caret.line >= 0 && caret.line < lines.length
			? lines[caret.line]
			: undefined;
	if (
		typeof line !== "string" ||
		!Number.isInteger(caret.col) ||
		caret.col < 0 ||
		caret.col > line.length
	) {
		return { ok: false, reason: "caret_out_of_range" };
	}
	const prefix = line.slice(0, caret.col);
	const suffix = line.slice(caret.col);
	const before = [...lines.slice(0, caret.line), prefix].join("\n");
	const after = [suffix, ...lines.slice(caret.line + 1)].join("\n");
	const [left, right] = splicePadding(before, text, after);
	const payload = left + text + right;
	const predictedLine = prefix + payload + suffix;
	const predicted = [...lines];
	predicted[caret.line] = predictedLine;
	return {
		ok: true,
		payload,
		predictedText: predicted.join("\n"),
		predictedLine,
		prefix,
		suffix,
		caret: { line: caret.line, col: caret.col + utf16Len(payload) },
	};
}

/** The verified splice — ONE synchronous UI turn, no awaits (the 5 s ACK
 * deadline starts at the offer write, so nothing here may yield).
 *
 * 1. The checkpoint must be live (S3 assertLive) — else `revoked` (the
 *    revoke already sent lost(); no editor call, no ack).
 * 2. Empty text ⇒ `zero_diff`: acked with NO mutation and NO re-pin.
 * 3. Not insertable / caret out of range ⇒ `refused`: ONE warning + revoke
 *    (→ client.lost()); ZERO editor calls, no ack.
 * 4. Inside the guard's own-mutation bracket (S3's only revocation
 *    exemption): EXACTLY ONE insertTextAtCursor (one undo snapshot). A thrown
 *    call falls through to the read-back — which alone decides.
 * 5. Read back the ENTIRE joined text AND the caret; compare against the
 *    prediction exactly (code points, UTF-16 caret; never folded). The
 *    prefix/suffix on the caret line are compared separately for the
 *    diagnostic only.
 * 6. Exact match ⇒ re-pin the checkpoint ONCE (revision + caret advanced,
 *    local — no socket write); a failed re-pin ⇒ `uncertain`.
 * 7. Any mismatch/exception ⇒ `uncertain`: ONE warning, revoke — NO retry,
 *    NO undo, NO whole-buffer rewrite, NO compensation; the text stays as-is.
 * 8. Applied ⇒ requestRender, then ack(seq) LAST; a false ack ⇒ ONE warning
 *    + revoke("client_lost") — the edit was verified but the daemon is not
 *    convinced; the daemon retains its recovery. Never a second ack. */
export function applySplice(
	editor: SpliceEditor,
	guard: TargetGuard,
	offer: { seq: number; text: string },
	deps: SpliceDeps,
): SpliceOutcome {
	// 1. liveness — a dead checkpoint revokes before anything runs.
	let cp: TargetCheckpoint;
	try {
		cp = guard.assertLive();
	} catch {
		return { kind: "revoked", seq: offer.seq };
	}
	// 2. zero-diff: an empty final is acknowledged, never mutated, never re-pinned.
	if (offer.text === "") {
		deps.ack(offer.seq);
		return { kind: "zero_diff", seq: offer.seq };
	}
	// 3. refusals BEFORE mutation (never clean up the payload here).
	if (!isInsertableExactly(offer.text)) {
		deps.warn(
			"voice-typing: final contains characters this editor cannot insert exactly — delivery refused",
		);
		guard.revoke("not_insertable");
		return { kind: "refused", seq: offer.seq, reason: "not_insertable" };
	}
	const plan = planSplice(editor.getLines(), editor.getCursor(), offer.text);
	if (!plan.ok) {
		deps.warn(
			"voice-typing: the caret no longer addresses a splicable position — delivery refused",
		);
		guard.revoke("caret_out_of_range");
		return { kind: "refused", seq: offer.seq, reason: plan.reason };
	}
	// 4–7. the own-mutation bracket; the read-back alone decides "applied".
	guard.beginOwnMutation();
	let outcome: SpliceOutcome;
	try {
		let threw = false;
		try {
			editor.insertTextAtCursor(plan.payload);
		} catch {
			threw = true; // ambiguity, not verdict — the read-back decides below
		}
		let textExact = false;
		let caretExact = false;
		let neighboursExact = false;
		try {
			const now = editor.getLines();
			textExact = now.join("\n") === plan.predictedText;
			neighboursExact = now[plan.caret.line] === plan.predictedLine;
			const cur = editor.getCursor();
			caretExact = cur.line === plan.caret.line && cur.col === plan.caret.col;
		} catch {
			// a read-back failure is uncertainty too
		}
		const exact = textExact && caretExact && neighboursExact;
		if (!exact) {
			const why = !textExact
				? threw
					? "the insert threw and the draft differs from the prediction"
					: "the draft differs from the prediction"
				: !caretExact
					? "the caret drifted from the prediction"
					: "the text around the insertion changed";
			outcome = { kind: "uncertain", seq: offer.seq, reason: why };
		} else {
			// Advance the checkpoint ONCE: the verified edit's revision + caret.
			const repin = guard.pin({ sendContext: cp.sendContext });
			outcome = repin.ok
				? { kind: "applied", seq: offer.seq, caret: plan.caret }
				: { kind: "uncertain", seq: offer.seq, reason: "re_pin_failed" };
		}
	} finally {
		guard.endOwnMutation();
	}
	if (outcome.kind === "uncertain") {
		deps.warn(
			`voice-typing: splice unverified (${outcome.reason}) — delivery stopped; your words remain recoverable on the daemon`,
		);
		guard.revoke("uncertain");
		return outcome;
	}
	// 8. render FIRST, ack LAST — exactly once.
	deps.requestRender();
	if (!deps.ack(offer.seq)) {
		deps.warn(
			"voice-typing: the verified edit could not be acknowledged — delivery stopped; recover with voicectl recover",
		);
		guard.revoke("client_lost");
	}
	return outcome;
}

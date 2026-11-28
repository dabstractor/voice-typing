// integrations/pi/test/mock-editor.ts — the splice-test editor fixture
// (P1.M2.T1.S4). Models pi-tui's Editor semantics BY CONTRACT (the real
// editor's Unicode/Undo qualification is T10c, P1.M2.T3.S2): UTF-16 cols,
// ONE undo snapshot per programmatic op, caret lands end-of-insert,
// CR/LF→\n and TAB→4-spaces normalization (so a payload the real editor
// would deform lands visibly desynced), one change event per op (revision
// bumps ALWAYS — S1's getter — listeners fire only outside own mutations),
// setText() THROWS (whole-buffer rewrite is forbidden in the splice path).
// NO socket, NO PTY, NO desktop (R.7).

/** The editor surface applySplice consumes (structural; VoiceEditor and this
 * fixture both satisfy it). */
export interface SpliceEditorLike {
	getLines(): string[];
	getCursor(): { line: number; col: number };
	insertTextAtCursor(text: string): void;
}

/** How insertTextAtCursor behaves (the failure-matrix knobs):
 * - "ok" — normal pi-tui semantics.
 * - "throw" — the primitive throws BEFORE mutating (daemon/wire-style failure).
 * - "throwAfterInsert" — the mutation LANDED, then the call threw (the exact
 *   ambiguity the read-back exists to resolve: exact read-back ⇒ applied).
 * - "wrongText" — the insert lands SHORT by one unit (read-back mismatch).
 * - "caretDrift" — the insert lands, but the caret drifts +1 (mismatch).
 * - "nfcFold" — the editor folds the payload (é composed) — never fold in S4. */
export type InsertBehavior =
	| "ok"
	| "throw"
	| "throwAfterInsert"
	| "wrongText"
	| "caretDrift"
	| "nfcFold";

export class MockEditor {
	lines: string[];
	cursorLine: number;
	cursorCol: number;
	/** The wrapper's change counter (bumped on EVERY change event, own or not). */
	revision = 0;
	/** Knobs for the failure matrix. */
	insertBehavior: InsertBehavior = "ok";
	/** Flip AFTER a splice's insert to make the re-pin refuse (paste marker). */
	eligibilityAfterEditOk = true;
	selection = false;
	mode: unknown = "prompt";
	eligibilityOk = true;
	/** Observation hooks (TargetGuard chains onto these; the test may too). */
	onKeyObserved: ((data: string) => void) | null = null;
	onInputSettled: (() => void) | null = null;
	onTextChanged: ((text: string) => void) | null = null;
	onSubmitObserved: ((text: string) => void) | null = null;
	/** Call counters (exact-once laws). */
	calls = { insertTextAtCursor: 0, setText: 0, undo: 0, undoSnapshots: 0 };
	/** Every inserted payload, in order (ONE per applied offer). */
	insertedTexts: string[] = [];
	private readonly undoStack: Array<{ lines: string[]; line: number; col: number }> = [];
	private ownMutation = false;

	constructor(lines: string[] = [""], caret?: { line: number; col: number }) {
		this.lines = [...lines];
		this.cursorLine = caret?.line ?? 0;
		this.cursorCol = caret?.col ?? 0;
	}

	// --- the read surface (copies out — the real getLines returns a copy) ---

	getText(): string {
		return this.lines.join("\n");
	}

	getLines(): string[] {
		return [...this.lines];
	}

	getCursor(): { line: number; col: number } {
		return { line: this.cursorLine, col: this.cursorCol };
	}

	eligibility(): { ok: boolean; reason?: string } {
		return this.eligibilityOk ? { ok: true } : { ok: false, reason: "paste marker" };
	}

	hasSelection(): boolean {
		return this.selection;
	}

	// --- the mutation surface ---

	/** FORBIDDEN in the splice path — the fixture fails the test if it is called. */
	setText(_text: string): never {
		this.calls.setText += 1;
		throw new Error("forbidden: whole-buffer rewrite is not part of the splice path");
	}

	/** pi-tui semantics: ONE undo snapshot, normalize (CR/LF→\n, TAB→spaces),
	 * split on \n (multi-line inserts CHANGE the line count), caret at
	 * end-of-insert (UTF-16 units), ONE change event at the end. */
	insertTextAtCursor(text: string): void {
		this.calls.insertTextAtCursor += 1;
		if (this.insertBehavior === "throw") {
			throw new Error("simulated insertTextAtCursor failure (nothing landed)");
		}
		if (!text) return; // real editor: empty insert is a no-op (no snapshot)
		this.pushUndoSnapshot();
		const normalized = this.normalizeText(text);
		const ins =
			this.insertBehavior === "nfcFold" ? normalized.normalize("NFC") : normalized;
		const landed =
			this.insertBehavior === "wrongText" && ins.length > 0 ? ins.slice(0, -1) : ins;
		const parts = landed.split("\n");
		const line = this.lines[this.cursorLine] ?? "";
		const before = line.slice(0, this.cursorCol);
		const after = line.slice(this.cursorCol);
		if (parts.length === 1) {
			this.lines[this.cursorLine] = before + parts[0] + after;
			this.cursorCol += parts[0].length;
		} else {
			const last = parts[parts.length - 1] ?? "";
			this.lines.splice(
				this.cursorLine,
				1,
				before + (parts[0] ?? ""),
				...parts.slice(1, -1),
				last + after,
			);
			this.cursorLine += parts.length - 1;
			this.cursorCol = last.length;
		}
		if (this.insertBehavior === "caretDrift") this.cursorCol += 1;
		this.insertedTexts.push(text);
		if (this.insertBehavior === "throwAfterInsert") {
			throw new Error("simulated insertTextAtCursor failure (AFTER the mutation landed)");
		}
		this.afterEdit(); // eligibility may degrade (re-pin refusal knob)
		this.fireChange();
	}

	/** Test tool: user typing (direct state change + change event; NOT a
	 * programmatic op — no undo snapshot, exactly like real keystrokes). */
	typeText(text: string): void {
		const line = this.lines[this.cursorLine] ?? "";
		const before = line.slice(0, this.cursorCol);
		const after = line.slice(this.cursorCol);
		this.lines[this.cursorLine] = before + text + after;
		this.cursorCol += text.length;
		this.fireChange();
	}

	/** Test tool: ONE undo step (restores the last programmatic snapshot:
	 * exact pre-splice text + caret; neighbours untouched). */
	undo(): void {
		this.calls.undo += 1;
		const snap = this.undoStack.pop();
		if (!snap) throw new Error("nothing to undo");
		this.lines = snap.lines;
		this.cursorLine = snap.line;
		this.cursorCol = snap.col;
	}

	// --- internals ---

	private normalizeText(text: string): string {
		return text.replace(/\r\n/g, "\n").replace(/\r/g, "\n").replace(/\t/g, "    ");
	}

	private pushUndoSnapshot(): void {
		this.calls.undoSnapshots += 1;
		this.undoStack.push({
			lines: [...this.lines],
			line: this.cursorLine,
			col: this.cursorCol,
		});
	}

	/** Re-pin refusal knob: after an edit, eligibility may report a paste marker. */
	private afterEdit(): void {
		if (!this.eligibilityAfterEditOk) this.eligibilityOk = false;
	}

	/** ONE change event per op — revision bumps ALWAYS (S1's getter law),
	 * listeners fire only outside S1's own-mutation flag. */
	private fireChange(): void {
		this.revision += 1;
		if (!this.ownMutation) this.onTextChanged?.(this.getText());
	}

	/** S1's bracket (suppression only; the tests rarely need it — the guard's
	 * own bracket is what applySplice uses). */
	runOwnMutation<T>(fn: () => T): T {
		this.ownMutation = true;
		try {
			return fn();
		} finally {
			this.ownMutation = false;
		}
	}
}

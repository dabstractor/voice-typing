// integrations/pi/src/guard.ts — TargetGuard: the sticky pin/revoke state
// machine around a TargetCheckpoint (P1.M2.T1.S3).
//
// LAWS (editor_apis.md + PRD §4.8.1 C, all TEST-pinned in test/guard.test.ts):
//   - REVOKE FIRST, THEN DELEGATE. revoke() completes (client.lost() — local
//     delivery dead) synchronously BEFORE the base editor sees the input or
//     the matcher dispatches app.editor.external. Order is asserted in tests.
//   - REMAPS. app.editor.external is resolved by the keybindings matcher, not
//     a fixed chord: the default matcher consults editor.keybindings.matches,
//     so a remapped chord still revokes as "external_action".
//   - STICKY. revoke() is idempotent and never un-revokes; a new explicit
//     Start builds a NEW guard (pin() on a revoked guard refuses).
//   - ONE EXEMPTION. The own-mutation bracket (S4's verified splice) is the
//     only observation that does not revoke — every user key, external edit
//     (incl. edit-and-return where text+caret end at the pinned state), caret
//     move, paste marker, submit, selection, mode change, replacement,
//     shutdown and client loss revokes.
import {
	gatherFacts,
	isCheckpointLive,
	pinTarget,
	reportedMode,
	type PinResult,
	type PinTargetEditor,
	type RevocationReason,
	type TargetCheckpoint,
	type TargetMount,
} from "./target.ts";

/** Keybinding matcher consulted from the input observation (remap-aware). */
export interface ExternalKeyMatcher {
	isExternal(data: string): boolean;
}

/** Raised by assertLive() when the checkpoint is gone (S4 aborts its splice). */
export class TargetLostError extends Error {
	readonly reason: RevocationReason | "not_pinned";

	constructor(reason: RevocationReason | "not_pinned") {
		super(`voice-typing: target lost (${reason}) — no splice may run`);
		this.name = "TargetLostError";
		this.reason = reason;
	}
}

/** The editor surface the guard observes (structural; VoiceEditor satisfies
 * it once S3's additive hooks land: onSubmitObserved + onInputSettled). */
export interface GuardEditor extends PinTargetEditor {
	/** Pre-delegation keystroke observation (S1 fires before super.handleInput). */
	onKeyObserved?: ((data: string) => void) | null;
	/** Post-application observation (after super.handleInput / caret moves). */
	onInputSettled?: (() => void) | null;
	/** Non-own text-change observation (S1's accessor chain). */
	onTextChanged?: ((text: string) => void) | null;
	/** Pre-app-chain submit observation (S3's additive hook). */
	onSubmitObserved?: ((text: string) => void) | null;
	/** Keybindings for the DEFAULT matcher (remap-aware external detection).
	 * VoiceEditor stores the manager as `voiceKeybindings` (the base class's
	 * `keybindings` is private and stays shadowed out of this contract). */
	voiceKeybindings?: { matches(data: string, keybinding: string): boolean };
}

export interface TargetGuardDeps {
	mount: TargetMount;
	editor: GuardEditor;
	/** Provider for the CURRENT native client — lost() goes to the live one.
	 * Structural: only lost() is consumed (NativeSessionClient satisfies it). */
	client: () => { lost(): void } | null;
	/** Optional matcher override; default consults editor.keybindings for
	 * "app.editor.external" (remap-safe). */
	matcher?: ExternalKeyMatcher;
	supportedModes?: readonly string[];
	now?: () => number;
}

/** Sticky per-Start target guard: pin → observe → revoke (→ client.lost()).
 * Construct one per explicit Start; never reuse after revocation. */
export class TargetGuard {
	private readonly deps: TargetGuardDeps;
	private cp: TargetCheckpoint | null = null;
	private pinnedText = "";
	private own = false;
	private dead = false;
	private lastReason: RevocationReason | null = null;
	private readonly detachers: Array<() => void> = [];
	private readonly matcher: ExternalKeyMatcher;

	constructor(deps: TargetGuardDeps) {
		this.deps = deps;
		this.matcher = deps.matcher ?? {
			isExternal: (data: string) =>
				deps.editor.voiceKeybindings?.matches(data, "app.editor.external") === true,
		};
	}

	/** True while a pinned checkpoint has not been revoked. */
	get live(): boolean {
		return this.cp !== null && !this.dead;
	}

	/** The pinned checkpoint, or null once revoked (context cleared). */
	get checkpoint(): TargetCheckpoint | null {
		return this.dead ? null : this.cp;
	}

	/** The reason the checkpoint died (null while live). */
	get revocationReason(): RevocationReason | null {
		return this.lastReason;
	}

	/** Explicit Start: pin in one synchronous turn + seed. A refusal is
	 * returned for VISIBLE surfacing — the caller never writes to the socket.
	 * On a revoked guard this refuses (never resurrects; build a new guard). */
	pin(opts: { sendContext?: boolean } = {}): PinResult {
		if (this.dead) return { ok: false, reason: "unsupported" };
		const result = pinTarget(this.deps.mount, this.deps.editor, {
			sendContext: opts.sendContext,
			supportedModes: this.deps.supportedModes,
			now: this.deps.now,
		});
		if (!result.ok) return result;
		this.cp = result.checkpoint;
		this.pinnedText = this.deps.editor.getText(); // for edit-and-return detection
		this.attach();
		return result;
	}

	/** Invalidate the checkpoint FIRST (idempotent, sticky): clear the
	 * seed/checkpoint context, detach observations, disable client delivery
	 * (lost()) synchronously BEFORE returning. Never un-revokes. */
	revoke(reason: RevocationReason): void {
		if (this.dead) return;
		this.dead = true;
		this.lastReason = reason;
		this.cp = null;
		this.pinnedText = "";
		this.detach();
		this.deps.client()?.lost(); // delivery dead BEFORE this call returns
	}

	/** S4's pre-splice check: the checkpoint or a TargetLostError (abort —
	 * never compensate, never resnapshot to heal). */
	assertLive(): TargetCheckpoint {
		if (this.dead || this.cp === null) {
			throw new TargetLostError(this.lastReason ?? "not_pinned");
		}
		return this.cp;
	}

	/** The ONLY revocation exemption: S4's own verified splice bracket. */
	beginOwnMutation(): void {
		this.own = true;
	}

	endOwnMutation(): void {
		this.own = false;
	}

	runOwnMutation<T>(fn: () => T): T {
		this.beginOwnMutation();
		try {
			return fn();
		} finally {
			this.endOwnMutation();
		}
	}

	// --- observations (wired to the editor hooks while pinned; public for tests) ---

	/** Pre-delegation input (onKeyObserved): external chord (remap-aware) ⇒
	 * "external_action", any other key ⇒ "user_input" — revoked BEFORE the
	 * base/matcher sees the data; the input is forwarded unchanged by S1. */
	observeInput(data: string): void {
		if (!this.live || this.own) return;
		this.revoke(this.matcher.isExternal(data) ? "external_action" : "user_input");
	}

	/** Post-application input (onInputSettled): paste marker, selection, mode
	 * change or caret move — whichever the applied key/mouse produced. */
	observeSettled(): void {
		if (!this.live || this.own) return;
		const cp = this.cp as TargetCheckpoint;
		if (gatherFacts(this.deps.mount, this.deps.editor).hasPasteMarker) {
			this.revoke("paste");
			return;
		}
		if (!this.deps.mount.valid() || !this.deps.mount.checkMounted()) {
			this.revoke("replaced");
			return;
		}
		if (this.deps.editor.hasSelection?.() === true) {
			this.revoke("selection");
			return;
		}
		if (!isCheckpointLive(this.deps.editor, cp)) {
			// revision unchanged here (no change event fired), so a live-check
			// failure at settled time is a caret move or a mode change.
			this.revoke(
				reportedMode(this.deps.editor) !== cp.mode ? "mode_change" : "caret_move",
			);
		}
	}

	/** Non-own text change (onTextChanged): paste marker ⇒ "paste"; selection
	 * ⇒ "selection"; text+caret equal to the pinned state ⇒ "edit_and_return"
	 * (still a loss); otherwise ⇒ "edit". */
	observeChange(text: string): void {
		if (!this.live || this.own) return;
		const cp = this.cp as TargetCheckpoint;
		if (gatherFacts(this.deps.mount, this.deps.editor).hasPasteMarker) {
			this.revoke("paste");
			return;
		}
		if (!this.deps.mount.valid() || !this.deps.mount.checkMounted()) {
			this.revoke("replaced");
			return;
		}
		if (this.deps.editor.hasSelection?.() === true) {
			this.revoke("selection");
			return;
		}
		const caret = this.deps.editor.getCursor?.();
		const same =
			text === this.pinnedText &&
			caret !== undefined &&
			caret.line === cp.caret.line &&
			caret.col === cp.caret.col;
		this.revoke(same ? "edit_and_return" : "edit");
	}

	/** Submit activation (onSubmitObserved) — revoked BEFORE the app's submit
	 * handler runs (delegation happens after the observer chain). */
	observeSubmit(_text: string): void {
		if (!this.live || this.own) return;
		this.revoke("submit");
	}

	// --- hook wiring (chain — never replaces existing observers; detach on revoke) ---

	private attach(): void {
		const ed = this.deps.editor;
		const prevKey = ed.onKeyObserved ?? null;
		const prevSettled = ed.onInputSettled ?? null;
		const prevChange = ed.onTextChanged ?? null;
		const prevSubmit = ed.onSubmitObserved ?? null;
		ed.onKeyObserved = (data: string) => {
			prevKey?.(data); // existing observers (S1 telemetry) keep working
			this.observeInput(data);
		};
		ed.onInputSettled = () => {
			prevSettled?.();
			this.observeSettled();
		};
		ed.onTextChanged = (text: string) => {
			prevChange?.(text);
			this.observeChange(text);
		};
		ed.onSubmitObserved = (text: string) => {
			this.observeSubmit(text); // revoke BEFORE the app chain (prev runs after)
			prevSubmit?.(text);
		};
		this.detachers.push(() => {
			ed.onKeyObserved = prevKey;
			ed.onInputSettled = prevSettled;
			ed.onTextChanged = prevChange;
			ed.onSubmitObserved = prevSubmit;
		});
	}

	private detach(): void {
		for (const off of this.detachers.splice(0)) off();
	}
}

// Re-export for guard consumers (S4 imports from one place).
export type {
	PinResult,
	PinTargetEditor,
	RevocationReason,
	TargetCheckpoint,
	TargetMount,
} from "./target.ts";

// integrations/pi/src/ui/command_stage.ts — the pure typed-command staging
// recognizer (P1.M3.T3.S3; BUG-005).
//
// While a dictation session is LIVE on the mounted editor and the prompt is
// GENUINELY EMPTY, a user typing one of the eligible control tokens
// (`/voice-stop`, `/voice-cancel`, or a registered alias command name) would
// otherwise lose the session as `user_input` the moment the first `/` is
// observed (TargetGuard.observeInput) — and even with a key exemption, Pi's
// submit path would rewrite + clear the pinned draft before any command
// handler ran. So the token is recognized OUTSIDE the draft: printable
// "/"-prefixed prefixes of an eligible token are HELD in a transient,
// editor-external buffer (the keys never reach the draft, the guard, or any
// observer); Enter on an EXACT token confirms the action; EVERYTHING ELSE
// (any non-printable chunk, a prefix break, the length cap, Enter on a strict
// prefix, lost liveness, the idle timer) REPLAYS the held chunks in order
// through the editor's ordinary unstaged routing — byte-identical to a world
// where staging never existed. A mount that is GONE (replaced/unmounted)
// DROPS the held keys: nothing is ever replayed into a replacement.
//
// PURE MODULE (static tripwire, test/ui-tripwire.test.ts): no Pi imports, no
// editor access, no real timers of its own — the editor injects {setTimer,
// clearTimer} via deps.timers and tests inject fakes. The timer NEVER
// confirms; it only triggers the replay (or the drop), it is cleared on every
// resolution, and stale fires are no-ops via a generation token.

/** The actions a typed token may confirm (Start is NEVER staged: idle typing
 * must stay Pi's native /voice-start command, and during a live session a
 * typed start stays ordinary input — fail shut, Critical #6). */
export type StageAction = "stop" | "cancel";

/** One eligible token. `name` is WITHOUT the leading "/" (the command name as
 * registered, e.g. "voice-stop"). */
export interface CommandToken {
	action: StageAction;
	name: string;
}

/** What callers may HAND the stage (deps.tokens / setTokens): "start" entries
 * are accepted and IGNORED — start commands are never staged (Critical #6:
 * idle typing must stay Pi's native /voice-start; a typed start during a live
 * session stays ordinary input). */
export type CommandTokenInput = { action: StageAction | "start"; name: string };

/** The mounted-target state as evaluated by the editor at call time. */
export type TargetState = "live" | "inactive" | "gone";

/** Timer seam (Critical #3): the recognizer owns NO real timers. The editor
 * supplies the globals by default; tests inject fakes. */
export interface StageTimers {
	setTimer(fn: () => void, ms: number): unknown;
	clearTimer(handle: unknown): void;
}

export interface StageDeps {
	/** The eligible token source (read live at use time; `setTokens` on the
	 * stage overrides it). Start entries are ignored wherever they appear. */
	tokens(): readonly CommandTokenInput[];
	/** Liveness, evaluated at call time (mount identity + guard live). */
	state(): TargetState;
	/** The timer seam, read at use time so tests can swap it mid-flight. */
	timers(): StageTimers;
	/** Idle gap between staged chunks that resolves the stage as a replay. */
	idleTimeoutMs: number;
	/** Staged-buffer cap (default 33 = "/" + a full 32-char command name — a
	 * longer buffer can never complete a token, so it is replayed at once). */
	maxBufferLength?: number;
	/** Host Enter semantics (Critical #4): the host's matcher must accept the
	 * data as Enter, minus bare "\n" — bare LF is a NEWLINE in the base editor,
	 * never a submit, so it must never confirm. */
	isEnter(data: string): boolean;
	/** Idle-timeout resolution: the stage is already cleared; `held` is the
	 * ordered held chunks. Fired ONLY when the target is not "gone" (a gone
	 * mount drops — nothing is replayed into a replacement). */
	onTimeout(held: string[]): void;
	/** The stage's visible state changed (armed, grew, or resolved) — the
	 * editor requests a render so the top-border hint tracks the buffer. */
	onChange(): void;
}

export type FeedResult =
	| { kind: "pass" } // not ours — route the key through the ordinary path
	| { kind: "held" } // consumed into the stage (never reaches the draft)
	| { kind: "confirmed"; action: StageAction } // Enter on an exact token
	| { kind: "replay"; held: string[] } // held chunks + the triggering chunk last
	| { kind: "dropped" }; // mount gone: nothing is replayed, ever

export interface CommandStage {
	/** Feed one input chunk. While a stage is active `promptEmpty` is not
	 * consulted (the buffer lives outside the draft); arming requires it. */
	feed(data: string, ctx: { promptEmpty: boolean }): FeedResult;
	active(): boolean;
	/** The visible staging hint, e.g. "/voice-st▏", or undefined when idle. */
	display(): string | undefined;
	/** Replace the eligible tokens (stop/cancel only; start entries ignored).
	 * If a stage is currently active, its held chunks resolve like the idle
	 * timer (replay as ordinary input; the old token set staged them). */
	setTokens(tokens: readonly CommandTokenInput[]): void;
	/** Drop + clear the timer (tests/unmount). Pass when nothing is staged. */
	reset(): FeedResult;
}

/** Idle gap that resolves a stage as a replay: bounded, human-typing-safe
 * (readline keyseq-timeout is 500 ms, zsh KEYTIMEOUT 0.4 s — both tuned to
 * disambiguate ESC prefixes, far too short for typing a word). */
export const STAGE_IDLE_TIMEOUT_MS = 2000;

/** Staged-buffer cap: "/" + a full COMMAND_RE name (≤ 32 chars). */
const DEFAULT_MAX_BUFFER_LENGTH = 33;

/** Printable-only text: every code point ≥ 0x20, none 0x7F, none ESC — a
 * chunk containing ANY non-printable byte (Ctrl chord, ESC sequence, CR, LF,
 * DEL, paste markers) is a WHOLE-chunk deviation, never split. */
function printableOnly(s: string): boolean {
	if (s.length === 0) return false;
	for (const ch of s) {
		const c = ch.codePointAt(0) ?? 0;
		if (c < 0x20 || c === 0x7f) return false;
	}
	return true;
}

export function createCommandStage(deps: StageDeps): CommandStage {
	const max = deps.maxBufferLength ?? DEFAULT_MAX_BUFFER_LENGTH;
	// The token list set via setTokens (takes precedence over deps.tokens()).
	let tokensOverride: CommandTokenInput[] | null = null;
	// The held input chunks, in arrival order (the staged buffer INCLUDING the
	// leading "/" of the first chunk). Empty ⇔ the stage is inactive.
	let held: string[] = [];
	// The live idle-timer handle (null when no timer is armed).
	let timer: unknown = null;
	// Generation token: bumped on every (re)arm; a pending callback whose
	// captured generation no longer matches is a stale no-op.
	let gen = 0;

	const eligible = (): Array<CommandTokenInput & { action: StageAction }> =>
		(tokensOverride ?? deps.tokens()).filter(
			(t): t is CommandTokenInput & { action: StageAction } => t.action !== "start",
		);

	const buffer = (): string => held.join("");

	/** Case-sensitive prefix rule: some eligible token's "/name" extends `buf`. */
	const isTokenPrefix = (buf: string): boolean =>
		eligible().some((t) => ("/" + t.name).startsWith(buf));

	/** The action whose "/name" EXACTLY equals `buf`, or null. */
	const exactAction = (buf: string): StageAction | null => {
		const hit = eligible().find((t) => "/" + t.name === buf);
		return hit ? hit.action : null;
	};

	const dropTimer = (): void => {
		if (timer !== null) {
			deps.timers().clearTimer(timer);
			timer = null;
		}
	};

	/** Arm (or restart) the idle timer for the current buffer. Only ever
	 * resolves as a replay/drop — it NEVER confirms (Critical #3). */
	const arm = (): void => {
		dropTimer();
		gen += 1;
		const myGen = gen;
		timer = deps.timers().setTimer(() => {
			if (myGen !== gen || held.length === 0) return; // stale or resolved
			expire();
		}, deps.idleTimeoutMs);
	};

	/** Timer-style resolution: clear the stage and hand the held chunks to the
	 * editor's replay — unless the mount is gone, in which case the stage
	 * simply clears (nothing is ever replayed into a replacement). */
	const expire = (): void => {
		const snapshot = held;
		held = [];
		dropTimer();
		deps.onChange(); // visibility off
		if (deps.state() !== "gone") deps.onTimeout(snapshot);
	};

	/** Resolve the active stage with a definite result (the result argument is
	 * built BEFORE this runs, so clearing `held` here is safe). */
	const resolve = (result: FeedResult): FeedResult => {
		dropTimer();
		held = [];
		deps.onChange(); // visibility off
		return result;
	};

	const feed = (data: string, ctx: { promptEmpty: boolean }): FeedResult => {
		if (held.length > 0) {
			// ACTIVE: classify the chunk against the staged buffer.
			const st = deps.state();
			if (st === "gone") return resolve({ kind: "dropped" });
			const buf = buffer();
			const action = st === "live" ? exactAction(buf) : null;
			if (deps.isEnter(data)) {
				if (action !== null) return resolve({ kind: "confirmed", action });
				// Enter on a strict prefix (or liveness lost): ordinary input.
				return resolve({ kind: "replay", held: [...held, data] });
			}
			if (st !== "live") {
				// Liveness lost mid-token: every further chunk is a deviation.
				return resolve({ kind: "replay", held: [...held, data] });
			}
			const next = buf + data;
			if (printableOnly(data) && next.length <= max && isTokenPrefix(next)) {
				held.push(data); // hold: the buffer stays outside the draft
				arm(); // every hold restarts the idle timer
				deps.onChange(); // the visible hint grew
				return { kind: "held" };
			}
			// Non-printable chunk, prefix break, or length cap: replay all.
			return resolve({ kind: "replay", held: [...held, data] });
		}
		// NOT ACTIVE: arm ONLY on a printable "/"-prefix of an eligible token in
		// a genuinely empty prompt while live — input that would otherwise be a
		// guaranteed user_input loss. Everything else keeps today's path.
		if (
			ctx.promptEmpty &&
			deps.state() === "live" &&
			data.length <= max &&
			printableOnly(data) &&
			data.startsWith("/") &&
			isTokenPrefix(data)
		) {
			held = [data];
			arm();
			deps.onChange(); // visibility on
			return { kind: "held" };
		}
		return { kind: "pass" };
	};

	return {
		feed,
		active: (): boolean => held.length > 0,
		display: (): string | undefined => (held.length > 0 ? buffer() + "▏" : undefined),
		setTokens: (tokens: readonly CommandTokenInput[]): void => {
			tokensOverride = [...tokens].filter((t) => t.action !== "start");
			if (held.length > 0) expire(); // staged under the OLD set → replay
		},
		reset: (): FeedResult => {
			if (held.length === 0) return { kind: "pass" };
			return resolve({ kind: "dropped" });
		},
	};
}

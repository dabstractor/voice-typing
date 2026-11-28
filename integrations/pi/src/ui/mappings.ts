// integrations/pi/src/ui/mappings.ts — validated, strictly opt-in shortcut/command
// mappings (PRD §4.10; P1.M2.T1.S6).
//
// Pattern adapted from pi-voice-stt — MIT, Copyright (c) 2026 pi-voice-stt
// contributors; see THIRD_PARTY_NOTICES.md:
//   - src/index.ts :270 registerCommand(name, {description, handler}) and
//     :524/:534 registerShortcut(key, {description, handler});
//   - src/utils/keybind.ts's '+'-joined, case-insensitive keybind parsing.
// Adaptations: keybinds are VALIDATED against pi 1.7.0's documented KeyId grammar
// (docs/keybindings.md: modifiers ctrl|shift|alt|super, each once; exactly one key:
// a-z, 0-9, named keys, f1-f12, or a symbol) — the reference's raw Kitty CSI-u
// interception inside handleInput is NOT adopted (we consume zero keys; pi's
// KeybindingsManager matches registered shortcuts). Commands carry the typed-
// slash-command hazard from architecture/editor_apis.md: a /command typed into a
// NONEMPTY draft changes/submits the draft.
//
// NOTHING is registered by default: registerMappings is exported for S5's opt-in
// config; importing this module has no side effects (tripwire-proven).

export type MappingAction = "start" | "stop" | "cancel";

export interface Mapping {
	action: MappingAction;
	shortcut?: string;
	command?: string;
	description?: string;
}

/** S2's registered command names — a custom mapping may never shadow them. */
export const BUILTIN_COMMANDS = ["voice-start", "voice-stop", "voice-cancel"] as const;

/** pi 1.7.0 named keys (docs/keybindings.md "Key syntax"; canonical casing). */
const NAMED_KEYS = [
	"escape",
	"esc",
	"enter",
	"return",
	"tab",
	"space",
	"backspace",
	"delete",
	"insert",
	"clear",
	"home",
	"end",
	"pageUp",
	"pageDown",
	"up",
	"down",
	"left",
	"right",
] as const;

/** pi 1.7.0 single-char symbol keys (docs/keybindings.md "Key syntax"). */
const SYMBOL_KEYS = new Set([
	"`", "-", "=", "[", "]", "\\", ";", "'", ",", ".", "/", "!", "@", "#", "$",
	"%", "^", "&", "*", "(", ")", "_", "+", "|", "~", "{", "}", ":", "<", ">", "?",
]);

const MODIFIER_ORDER = ["ctrl", "shift", "alt", "super"] as const;
type Modifier = (typeof MODIFIER_ORDER)[number];

const COMMAND_RE = /^[a-z][a-z0-9-]{0,31}$/;

export type KeybindParse =
	| { ok: true; keyId: string }
	| { ok: false; reason: string };

/** Validate + canonicalize one keybind ("Ctrl+Alt+S" → "ctrl+alt+s"). Requires at
 * least one modifier (a bare key would swallow normal typing) and exactly one key. */
export function parseKeybind(raw: string): KeybindParse {
	if (typeof raw !== "string" || raw.trim() === "") {
		return { ok: false, reason: "keybind must be a non-empty string" };
	}
	const parts = raw.split("+");
	if (parts.length < 2) {
		return {
			ok: false,
			reason: `keybind ${JSON.stringify(raw)} needs at least one modifier (ctrl/shift/alt/super) + a key`,
		};
	}
	const keyPart = parts[parts.length - 1]!;
	const modParts = parts.slice(0, -1);
	const mods = new Set<Modifier>();
	for (const part of modParts) {
		const mod = part.toLowerCase() as Modifier;
		if (!(MODIFIER_ORDER as readonly string[]).includes(mod)) {
			return { ok: false, reason: `unknown modifier ${JSON.stringify(part)} (use ctrl/shift/alt/super)` };
		}
		if (mods.has(mod)) {
			return { ok: false, reason: `duplicate modifier ${mod}` };
		}
		mods.add(mod);
	}
	const key = canonicalKey(keyPart);
	if (key === null) {
		return {
			ok: false,
			reason: `unknown key ${JSON.stringify(keyPart)} (use a-z, 0-9, a named key, f1-f12, or a symbol)`,
		};
	}
	const ordered = MODIFIER_ORDER.filter((m) => mods.has(m));
	return { ok: true, keyId: `${ordered.join("+")}+${key}` };
}

function canonicalKey(part: string): string | null {
	if (part.length === 1) {
		const lower = part.toLowerCase();
		if (/[a-z0-9]/.test(lower)) return lower;
		if (SYMBOL_KEYS.has(part)) return part; // symbols are case-sensitive as-is
		return null;
	}
	const named = NAMED_KEYS.find((k) => k.toLowerCase() === part.toLowerCase());
	if (named) return named;
	if (/^f([1-9]|1[0-2])$/i.test(part)) return `f${part.slice(1)}`;
	return null;
}

export type MappingParse =
	| { ok: true; mapping: Mapping }
	| { ok: false; reason: string };

/** Validate one user mapping: a known action and at least one of shortcut/command;
 * the command name must be a valid id and must not shadow a built-in. */
export function parseMapping(raw: unknown): MappingParse {
	if (typeof raw !== "object" || raw === null) {
		return { ok: false, reason: "mapping must be an object" };
	}
	const rec = raw as Record<string, unknown>;
	const action = rec["action"];
	if (action !== "start" && action !== "stop" && action !== "cancel") {
		return { ok: false, reason: `mapping action must be start|stop|cancel (got ${JSON.stringify(action)})` };
	}
	const shortcut = rec["shortcut"];
	const command = rec["command"];
	if (shortcut === undefined && command === undefined) {
		return { ok: false, reason: "mapping needs a shortcut or a command" };
	}
	const out: Mapping = { action };
	if (shortcut !== undefined) {
		if (typeof shortcut !== "string") {
			return { ok: false, reason: "mapping shortcut must be a string" };
		}
		const parsed = parseKeybind(shortcut);
		if (!parsed.ok) return { ok: false, reason: parsed.reason };
		out.shortcut = parsed.keyId;
	}
	if (command !== undefined) {
		if (typeof command !== "string") {
			return { ok: false, reason: "mapping command must be a string" };
		}
		if (!COMMAND_RE.test(command)) {
			return {
				ok: false,
				reason: `command ${JSON.stringify(command)} must match a-z, then a-z0-9/- (≤32 chars)`,
			};
		}
		if ((BUILTIN_COMMANDS as readonly string[]).includes(command)) {
			return { ok: false, reason: `command ${JSON.stringify(command)} is built-in and cannot be remapped` };
		}
		out.command = command;
	}
	if (rec["description"] !== undefined) {
		if (typeof rec["description"] !== "string") {
			return { ok: false, reason: "mapping description must be a string" };
		}
		out.description = rec["description"];
	}
	return { ok: true, mapping: out };
}

/** Structural surface of pi's ExtensionAPI this helper touches (public API only). */
export interface MappingHost {
	registerShortcut(key: string, def: { description?: string; handler: () => void }): void;
	registerCommand(name: string, def: { description: string; handler: () => void }): void;
}

/** The typed-slash-command hazard appended to EVERY command description
 * (architecture/editor_apis.md: a slash command typed into a nonempty draft
 * changes/submits it — commands are a convenience route only). */
const COMMAND_HAZARD =
	" (runs from an empty prompt; from a nonempty draft use the [start]/[stop]/[cancel] border controls or a shortcut)";

function describe(mapping: Mapping): string {
	return mapping.description ?? `voice-typing: ${mapping.action} dictation`;
}

export interface MappingRegistration {
	registered: { shortcuts: number; commands: number };
	skipped: Array<{ name: string; reason: string }>;
	/** P1.M3.T3.S2 (BUG-005): the PARSED + REGISTERED shortcut keys, verbatim as
	 * registered (canonical key ids; skipped entries and command-only mappings are
	 * absent). The mount feeds these to the shortcut arbiter as candidates. */
	keys: Array<{ action: MappingAction; key: string }>;
	/** P1.M3.T3.S3 (BUG-005): the PARSED + REGISTERED command names, verbatim as
	 * registered (skipped entries and shortcut-only mappings are absent). The
	 * mount feeds the stop/cancel ones to the typed-command stage as tokens;
	 * "start" commands stay native-only (never staged). Additive: `keys` and
	 * every existing field are unchanged. */
	commands: Array<{ action: MappingAction; name: string }>;
}

/** Register exactly the given mappings (never called by default — S5's opt-in
 * config is the only intended caller). Invalid entries are SKIPPED with a reason,
 * never thrown; valid entries register as shortcuts and/or commands, each handler
 * invoking `run(action)`. */
export function registerMappings(
	pi: MappingHost,
	mappings: Mapping[],
	run: (action: MappingAction) => void,
): MappingRegistration {
	const result: MappingRegistration = {
		registered: { shortcuts: 0, commands: 0 },
		skipped: [],
		keys: [],
		commands: [],
	};
	for (const raw of mappings) {
		const parsed = parseMapping(raw);
		if (!parsed.ok) {
			result.skipped.push({ name: String((raw as { action?: unknown })?.action ?? "mapping"), reason: parsed.reason });
			continue;
		}
		const mapping = parsed.mapping;
		if (mapping.shortcut !== undefined) {
			pi.registerShortcut(mapping.shortcut, {
				description: describe(mapping),
				handler: () => run(mapping.action),
			});
			result.registered.shortcuts += 1;
			result.keys.push({ action: mapping.action, key: mapping.shortcut });
		}
		if (mapping.command !== undefined) {
			pi.registerCommand(mapping.command, {
				description: `${describe(mapping)}${COMMAND_HAZARD}`,
				handler: () => run(mapping.action),
			});
			result.registered.commands += 1;
			result.commands.push({ action: mapping.action, name: mapping.command });
		}
	}
	return result;
}

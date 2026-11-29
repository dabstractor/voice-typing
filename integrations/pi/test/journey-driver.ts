// integrations/pi/test/journey-driver.ts — production-stack Pi journey driver (P1.M3.T1.S3).
//
// REAL: the SHIPPED client stack — session.ts (runVoiceAction / ensureVoiceClient /
// the callbacks / endMessage), NativeSessionClient, the node:net transport
// (connectNativeSocket), the TargetGuard, applySplice, REAL timers — talking over the
// canonical $XDG_RUNTIME_DIR/voice-typing/control.sock to the PRODUCTION
// VoiceTypingDaemon + ControlServer (tests/native_editor_harness.py). The socket path
// comes from xdgControlSocket() — VT_JOURNEY_SOCKET is an EXPECTATION to assert, never
// an injection. setVoiceIoForTest is NEVER called (storage/transport/timers stay real).
//
// CONTROLLED: the editor object — a MockEditor subclass mounted behind the real guard
// (NOT Pi's editor component; index.ts/editor.ts are never imported) — and the
// notification sink. The invalidating edit is a user-style mutation through the
// production hook order (onKeyObserved → typeText/onTextChanged → onInputSettled).
//
// NOT a Pi/Pi-Bolt TUI: this qualifies the real Pi CLIENT against the daemon. It does
// not replace the npm fake-peer suites (FakeTransport/FakeClock behind
// setVoiceIoForTest) or the real-TUI PTY qualification (tests/pi_t10c_pty.py,
// tests/pi_wrapper_smoke.py).
//
// IPC: JSON lines, one object per line, UTF-8. pytest → stdin:
//   {"tag": N, "op": "start"|"stop"|"cancel", "args"?: {...}}
//   {"tag": N, "op": "mutate", "args": {"text": "x"}}   — user-style edit
//   {"tag": N, "op": "snap"} | {"tag": N, "op": "quit"}
// stdout (the ONLY writer; diagnostics go to stderr):
//   {"event": "ready", "socket", "node", "draft", "caret"}
//   {"event": "notify", "level", "msg"} | {"event": "insert", "text", "colBefore", "colAfter"}
//   {"tag": N, "ok": true, ...} | {"tag": N, "ok": false, "error"}
// Run by tests/test_native_editor_journeys.py under VT_PI_NET=1 (Node ≥ 24, type
// stripping — erasable syntax only). Watchdog: 60 s → exit 75. stdin EOF ⇒ clean quit.
import { createInterface } from "node:readline";
import type { GuardEditor } from "../src/guard.ts";
import { TargetGuard } from "../src/guard.ts";
import { xdgControlSocketPath } from "../runtime.ts";
import {
	currentTargetGuard,
	currentVoiceClient,
	releaseVoiceClient,
	runVoiceAction,
	setNotifySink,
	setSpliceRender,
	setTargetGuardFactory,
} from "../session.ts";
import { MockEditor } from "./mock-editor.ts";

const LINE_CAP = 65536;

/** Every stdout byte is one JSON object + "\n". EPIPE (a dead pytest) ⇒ exit 0 —
 * a crashed parent never leaves this child looping. */
const out = (o: unknown): void => {
	try {
		process.stdout.write(`${JSON.stringify(o)}\n`);
	} catch {
		process.exit(0);
	}
};
/** Exit only after pending stdout bytes are flushed (process.exit drops them). */
const flushExit = (code: number): void => {
	process.stdout.write("", () => process.exit(code));
};
const diag = (msg: string): void => {
	process.stderr.write(`journey-driver: ${msg}\n`);
};

/** The controlled editor: MockEditor's exact semantics (UTF-16 caret, ONE undo
 * snapshot per programmatic op, one change event outside own mutations, the guard's
 * observation hooks already on the class) plus the ONLY test additions — the insert
 * log/event feed and the render counter. User typing stays on typeText() so the
 * mock's own change-event discipline mirrors editor.ts (non-own ⇒ onTextChanged). */
class JourneyEditor extends MockEditor {
	renders = 0;
	insertLog: Array<{ text: string; colBefore: number; colAfter: number }> = [];

	insertTextAtCursor(text: string): void {
		const colBefore = this.getCursor().col;
		super.insertTextAtCursor(text); // undo snapshot + fireChange (mock's own laws)
		this.insertLog.push({ text, colBefore, colAfter: this.getCursor().col });
		out({ event: "insert", text, colBefore, colAfter: this.getCursor().col });
	}
}

const ed = new JourneyEditor(
	[process.env.VT_JOURNEY_DRAFT ?? ""],
	{ line: 0, col: Number(process.env.VT_JOURNEY_CARET ?? 0) },
);

// --- boot: the PRODUCTION resolver decides the path; VT_JOURNEY_SOCKET is asserted ---
let resolved: string;
try {
	resolved = xdgControlSocketPath();
} catch (e) {
	diag(`socket resolution failed: ${e instanceof Error ? e.message : String(e)}`);
	process.exit(2);
}
const expect = process.env.VT_JOURNEY_SOCKET;
if (expect !== undefined && resolved !== expect) {
	diag(`socket mismatch: resolved ${resolved} != expected ${expect}`);
	process.exit(2);
}

setNotifySink((msg, level) => out({ event: "notify", level, msg }));
setSpliceRender(() => {
	ed.renders += 1;
});
// EXACTLY the hermetic rig's real-guard construction (test/loss-notice.test.ts):
setTargetGuardFactory(() => {
	return new TargetGuard({
		mount: { instance: () => ed, checkMounted: () => true, valid: () => true },
		editor: ed as unknown as GuardEditor,
		client: () => currentVoiceClient(),
	});
});

setTimeout(() => {
	process.stderr.write(
		"journey-driver: watchdog fired after 60000ms\n",
		() => process.exit(75),
	);
}, 60_000);

const clientState = (): { id: string; state: string } | null => {
	const c = currentVoiceClient();
	return c ? { id: c.id, state: c.state } : null;
};
const guardState = (): { live: boolean; reason: string | null } | null => {
	const g = currentTargetGuard();
	return g ? { live: g.live, reason: g.revocationReason } : null;
};

/** The invalidating edit — production hook order (editor.ts:291/194/293): the key
 * observation fires BEFORE the input applies, the non-own change event fires from
 * typeText's fireChange (the mock's own-mutation law), settled fires after. The REAL
 * guard revokes (sticky) and calls client.lost() itself — never driven from here. */
function userTypes(text: string): void {
	ed.onKeyObserved?.(text);
	ed.typeText(text);
	ed.onInputSettled?.();
}

function quit(): void {
	releaseVoiceClient();
	setTargetGuardFactory(null);
	setSpliceRender(null);
	setNotifySink(() => {});
}

out({
	event: "ready",
	socket: resolved,
	node: process.version,
	draft: ed.getLines(),
	caret: ed.getCursor(),
});

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
for await (const line of rl) {
	let req: { tag?: number; op?: string; args?: { text?: string } } = {};
	try {
		if (line.length > LINE_CAP) throw new Error(`request line exceeds ${LINE_CAP}`);
		req = line.length > 0 ? JSON.parse(line) : {};
	} catch (e) {
		out({ tag: req?.tag, ok: false, error: String(e instanceof Error ? e.message : e) });
		continue;
	}
	try {
		switch (req.op) {
			case "start": {
				const r = runVoiceAction("start", "journey", { sendContext: true });
				out({ tag: req.tag, ok: true, ...r, ...clientState() });
				break;
			}
			case "stop": {
				const r = runVoiceAction("stop", "journey");
				out({ tag: req.tag, ok: true, ...r, ...clientState() });
				break;
			}
			case "cancel": {
				const r = runVoiceAction("cancel", "journey");
				out({ tag: req.tag, ok: true, ...r, ...clientState() });
				break;
			}
			case "mutate": {
				userTypes(req.args?.text ?? "x");
				out({ tag: req.tag, ok: true, guard: guardState(), client: clientState() });
				break;
			}
			case "snap": {
				out({
					tag: req.tag,
					ok: true,
					draft: ed.getLines(),
					caret: ed.getCursor(),
					inserts: ed.insertLog.length,
					renders: ed.renders,
					client: clientState(),
					guard: guardState(),
				});
				break;
			}
			case "quit": {
				quit();
				out({ tag: req.tag, ok: true });
				flushExit(0);
				break;
			}
			default: {
				out({ tag: req.tag, ok: false, error: `unknown op ${String(req.op)}` });
			}
		}
	} catch (e) {
		out({ tag: req.tag, ok: false, error: e instanceof Error ? e.message : String(e) });
	}
}
// stdin EOF: the pytest side is gone — release everything so no child survives it.
quit();
flushExit(0);

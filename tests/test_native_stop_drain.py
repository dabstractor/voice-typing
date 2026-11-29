"""BUG-002 / P1.M3.T1.S1 — the REAL Pi NativeSessionClient drains a graceful Stop.

Cross-boundary regression (adapters.md §BUG-002 recipe): the production
`ControlServer` + `VoiceTypingDaemon` run on a PRIVATE socket (via
test_native_socket._build_env — fake host, NoBackend tripwire, injected clock/
timers; nothing reaches the desktop), and the REAL TypeScript
`NativeSessionClient` (integrations/pi/native-client.ts, no test double) runs in
a bounded Node subprocess over `node:net`, driving the same wire a real editor
would. The point is the REAL CLIENT's stop-family law:

  - Stop with an utterance in flight: the daemon emits `finishing` BEFORE the
    drain `final` (daemon.py's ordered pump); the client OFFERS the drain final
    (it no longer disables delivery on stop), the driver ACKs exactly once as
    the verified-splice analog, and the session ends `ended(stopped,
    nonrecoverable)` PROMPTLY (settle-kick driven — not the 5 s ack:timeout).
  - Cancel / target-lost while finishing (after a Stop): the client invalidates
    BEFORE the wire, escalates exactly ONE terminal frame, never ACKs/applies,
    and the daemon ends immediately (`cancelled` / `target_lost`).

Hermeticity: the daemon side never spawns anything (test_native_socket's
subprocess tripwire stays armed for every daemon path); the ONE deliberate
subprocess is this test's own Node driver — spawned via a REAL Popen reference
captured at import time (the tripwire patches the subprocess MODULE, not our
saved reference), bounded by read deadlines + a 30 s communicate-style kill and
a driver-side 15 s self-watchdog. Skips cleanly when `node` (>= 22,
--experimental-strip-types) is absent; the TS unit matrix
(integrations/pi/test/client.test.ts) remains the primary gate.

Run: cd /home/dustin/projects/voice-typing
     timeout 300 .venv/bin/python -m pytest tests/test_native_stop_drain.py -q
"""

from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from voice_typing.recorder_host import FinalClass, _CaptureBoundary

from test_daemon import _FakeHost  # noqa: F401  (repo convention: sibling-fake imports)
from test_native_lifecycle import _ev, _text_returned
from test_native_socket import _build_env, _emit_final, _until

REPO_ROOT = Path(__file__).resolve().parents[1]
PI_DIR = REPO_ROOT / "integrations" / "pi"

# The REAL Popen, captured BEFORE _build_env's subprocess tripwire patches the
# subprocess module. Only this test's Node driver may use it — every daemon-side
# path stays tripwired (the driver talks to the daemon over the real socket).
_REAL_POPEN = subprocess.Popen

NODE = shutil.which("node")


def _node_strip_types_ok() -> bool:
    """Node >= 22 (native TS type stripping) available? Bounded, import-time."""
    if NODE is None:
        return False
    try:
        out = subprocess.run(
            [NODE, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
        major = int(out.stdout.strip().lstrip("v").split(".")[0])
        return major >= 22
    except (ValueError, subprocess.SubprocessError, OSError):
        return False


pytestmark = pytest.mark.skipif(
    not _node_strip_types_ok(), reason="node >= 22 (strip-types) absent; TS unit matrix is the gate"
)

UID = 707  # the in-flight utterance id (the drain final's identity)
DRAIN_TEXT = "the drained final sentence"

# The Node driver: imports the REAL NativeSessionClient + net-transport (no test
# double — the point of this suite), wraps the transport to record every wire
# line, and follows a PHASE/PROCEED line protocol on stdin/stdout so the Python
# side can inject daemon-side drain events at exactly the right instants.
_DRIVER_TS = r"""
import { pathToFileURL } from "node:url";
import * as fs from "node:fs";
import * as readline from "node:readline";

const PI = process.env.PI_DIR;
const [socketPath, scenario] = process.argv.slice(2);const { connectNativeSocket } = await import(pathToFileURL(`${PI}/net-transport.ts`).href);
const { NativeSessionClient } = await import(pathToFileURL(`${PI}/native-client.ts`).href);

const wire = [];
const real = connectNativeSocket(socketPath);
const transport = {
	connect: (p) => real.connect(p),
	onData: (cb) => real.onData(cb),
	onClose: (cb) => real.onClose(cb),
	close: () => real.close(),
	write: async (line) => {
		wire.push(line);
		await real.write(line);
	},
};
const realClock = { now: () => Date.now(), setTimeout, clearTimeout: (h) => clearTimeout(h) };

const rec = {
	listening: [], offers: [], ackResults: [], ended: [], losses: [], rejected: [], warns: [],
	finishing: 0, finishingSeen: false,
	onListening(i) { this.listening.push(i); },
	onOffer(o) {
		this.offers.push(o);
		if (scenario === "stop") this.ackResults.push(client.ack(o.seq)); // the S4 verified-splice analog
	},
	onFinishing() { this.finishing += 1; this.finishingSeen = true; },
	onEnded(e) { this.ended.push(e); },
	onLoss(r) { this.losses.push(r); },
	onRejected(c) { this.rejected.push(c); },
	onWarn(m) { this.warns.push(m); },
};
const client = new NativeSessionClient({ transport, clock: realClock, path: socketPath, callbacks: rec });

const phase = (name) => fs.writeSync(1, `PHASE ${name}\n`);
const proceedWaiters = [];
readline.createInterface({ input: process.stdin }).on("line", (line) => {
	if (line.includes("PROCEED")) {
		const w = proceedWaiters.shift();
		if (w) w();
	}
});
const waitProceed = () => new Promise((res) => proceedWaiters.push(res));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function waitFor(fn, ms) {
	const t0 = Date.now();
	while (!fn()) {
		if (Date.now() - t0 > ms) throw new Error(`waitFor timeout (${ms}ms)`);
		await sleep(5);
	}
}
setTimeout(() => { // bounded self-watchdog: never wedge the parent's read
	fs.writeSync(2, "driver watchdog fired\n");
	process.exit(3);
}, 15000);

const t0 = Date.now();
await client.start({ context: "" });
await waitFor(() => rec.listening.length === 1, 15000);
phase("listening");
await waitProceed(); // pytest: the utterance is now in flight

let stopAt = null;
client.stop();
stopAt = Date.now();
await waitFor(() => rec.finishingSeen, 5000);
phase("draining");
await waitProceed(); // pytest delivers the drain final
if (scenario === "stop") {
	await waitFor(() => rec.ended.length === 1, 6000);
} else {
	await waitFor(() => rec.offers.length === 1, 5000); // the offer surfaced (delivery was alive)
	phase("offered");
	await waitProceed(); // pytest: invalidate now
	if (scenario === "cancel") {
		client.cancel();
		client.cancel(); // repeat: writes nothing (one escalation)
	} else {
		client.lost();
		client.lost();
	}
	rec.ackResults.push(client.ack(rec.offers[0].seq)); // must refuse: the slot died with the FIRST frame
	await waitFor(() => rec.ended.length === 1, 6000);
}
const count = (s) => wire.filter((w) => w.includes(`"cmd":"${s}"`)).length;
const result = {
	scenario, state: client.state,
	offers: rec.offers, ackResults: rec.ackResults,
	editorStartWrites: count("editor-start"), appliedWrites: count("applied"),
	stopWrites: count("stop"), cancelWrites: count("cancel"), lostWrites: count("lost"),
	ended: rec.ended, losses: rec.losses, rejected: rec.rejected, warns: rec.warns,
	finishingSeen: rec.finishingSeen, elapsedMs: Date.now() - stopAt,
};
fs.writeSync(1, `RESULT ${JSON.stringify(result)}\n`);
process.exit(0);
"""


class _NodeDriver:
    """The bounded Node subprocess: line protocol in, ONE RESULT JSON line out."""

    def __init__(self, tmp_path: Path, socket_path: str, scenario: str):
        import tempfile

        self._stderr_fh = tempfile.NamedTemporaryFile(
            "w+", suffix=".node-stderr", dir=str(tmp_path)
        )
        self._stderr_name = self._stderr_fh.name
        # The script lives in a pytest-managed file (stdin is reserved for the
        # PHASE/PROCEED protocol; argv carries socket + scenario).
        self._script = tmp_path / "pi_stop_driver.mjs"
        self._script.write_text(_DRIVER_TS)
        self._proc = _REAL_POPEN(
            [NODE, "--experimental-strip-types", str(self._script), socket_path, scenario],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr_fh,
            env=dict(os.environ, PI_DIR=str(PI_DIR)),
            cwd=str(PI_DIR),
        )
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._buf = b""

    def _readline(self, timeout: float) -> str:
        deadline = time.monotonic() + timeout
        while b"\n" not in self._buf:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssertionError(
                    f"node driver stalled (no line within {timeout}s); stderr tail:\n"
                    f"{self.stderr_tail()}"
                )
            r, _, _ = select.select([self._proc.stdout], [], [], left)
            if not r:
                continue
            chunk = os.read(self._proc.stdout.fileno(), 65536)
            if not chunk:
                raise AssertionError(
                    f"node driver exited early (rc={self._proc.poll()}); stderr tail:\n"
                    f"{self.stderr_tail()}"
                )
            self._buf += chunk
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def wait_phase(self, name: str, timeout: float = 20.0) -> None:
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssertionError(f"never reached PHASE {name}; stderr:\n{self.stderr_tail()}")
            line = self._readline(left)
            if line.startswith("PHASE ") and line[len("PHASE "):] == name:
                return
            if line.startswith("RESULT "):
                raise AssertionError(f"driver finished before PHASE {name}: {line}")

    def proceed(self) -> None:
        assert self._proc.stdin is not None
        self._proc.stdin.write(b"PROCEED\n")
        self._proc.stdin.flush()

    def result(self, timeout: float = 25.0) -> dict:
        while True:
            line = self._readline(timeout)
            if line.startswith("RESULT "):
                return json.loads(line[len("RESULT "):])
            # any other line (a stray phase) is tolerated — keep waiting for RESULT

    def stderr_tail(self) -> str:
        try:
            with open(self._stderr_name, "r", errors="replace") as fh:
                return fh.read()[-2000:]
        except OSError:
            return "<unreadable>"

    def close(self) -> None:
        """Bounded teardown on EVERY exit path (AGENTS.md): close stdin, kill, wait."""
        try:
            if self._proc.poll() is None:
                if self._proc.stdin is not None:
                    try:
                        self._proc.stdin.close()
                    except OSError:
                        pass
                self._proc.kill()
            self._proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            self._proc.kill()
        finally:
            try:
                self._stderr_fh.close()
            except OSError:
                pass


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """The production daemon harness (test_native_socket._build_env) + teardown."""
    e = _build_env(tmp_path, monkeypatch)
    yield e
    if getattr(e.d, "_drain_timer", None) is not None:
        e.d._drain_timer.cancel()  # best-effort: a drain watchdog armed by the stop path
    e.d._text_in_flight.clear()
    e.srv.stop()
    assert _until(lambda: len(e.sessions) == 0, timeout=5.0)
    assert not any(
        t.name.startswith("owner-pump") for t in threading.enumerate()
    ), "owner pump threads leaked"


def _start_driver(tmp_path, env: SimpleNamespace, scenario: str) -> _NodeDriver:
    driver = _NodeDriver(tmp_path, env.path, scenario)
    driver.wait_phase("listening")  # the REAL client reached listening over the real socket
    # The utterance is now "in flight" (production: run() inside recorder.text()):
    # the capture boundary + relay identity the daemon's drain snapshot and the
    # native final verdict both read.
    env.d._text_in_flight.set()
    env.d._host.capture_boundary = _CaptureBoundary(3, 1, 1, UID)
    env.d._host.relay_event = _ev(UID, cls=FinalClass.ACCEPTED)
    return driver


def test_stop_with_inflight_final_applies_once_and_ends_stopped(tmp_path, env):
    """Stop drains: ONE offer, ONE verified ACK, prompt ended(stopped, nonrecoverable)."""
    driver = _start_driver(tmp_path, env, "stop")
    try:
        driver.proceed()  # client.stop()
        driver.wait_phase("draining")  # the client SAW `finishing` (daemon ordered it first)
        driver.proceed()  # pytest: the drain final lands through the production on_final route
        _emit_final(env, UID, DRAIN_TEXT)
        _text_returned(env.d)  # run()'s text()-returned tail: complete the bounded ASR drain
        res = driver.result()

        assert res["editorStartWrites"] == 1
        assert res["stopWrites"] == 1
        assert res["offers"] == [{"seq": 1, "text": DRAIN_TEXT}], "the drain final SURFACES"
        assert res["ackResults"] == [True], "the verified splice ACKs the drain offer"
        assert res["appliedWrites"] == 1, "exactly ONE applied frame on the wire"
        assert res["ended"] == [{"reason": "stopped", "recoverable": False}]
        assert res["losses"] == [], "no ack:timeout, no spurious loss — stop is graceful"
        assert res["state"] == "ended"
        assert res["elapsedMs"] < 1000, f"prompt end (not the 5 s deadline): {res['elapsedMs']}ms"
        end = env.d.native_last_end()
        assert end is not None and end.reason == "stopped"
        assert env.be.typed == []  # tripwire: native text NEVER reaches the generic backend
    finally:
        driver.close()


@pytest.mark.parametrize("scenario,end_reason,frame,end_recoverable", [
    ("cancel", "cancelled", "cancel", True),  # daemon-authoritative: both end INTO the recovery store
    ("lost", "target_lost", "lost", True),  #   (the drain final stays recoverable — never lost text)
])
def test_invalidate_while_finishing_no_apply_no_ack(
    tmp_path, env, scenario, end_reason, frame, end_recoverable
):
    """Cancel/Lost while finishing: one terminal frame, the offer never applies/ACKs."""
    driver = _start_driver(tmp_path, env, scenario)
    try:
        driver.proceed()  # client.stop()
        driver.wait_phase("draining")
        driver.proceed()  # pytest: the drain final lands — the offer SURFACES (delivery alive)
        _emit_final(env, UID, DRAIN_TEXT)
        _text_returned(env.d)  # run()'s text()-returned tail: complete the bounded ASR drain
        driver.wait_phase("offered")
        driver.proceed()  # the invalidation + the (refused) ack probe
        res = driver.result()

        assert res["offers"] == [{"seq": 1, "text": DRAIN_TEXT}]
        assert res["ackResults"] == [False], "the outstanding offer was dead the instant cancel/lost ran"
        assert res["appliedWrites"] == 0, "never applies"
        assert res[f"{frame}Writes"] == 1, "exactly ONE terminal escalation frame"
        other = "lost" if scenario == "cancel" else "cancel"
        assert res[f"{other}Writes"] == 0, "no second stop-family frame"
        assert res["ended"] == [{"reason": end_reason, "recoverable": end_recoverable}]
        assert res["losses"] == [], "a daemon-confirmed invalidation is not a client loss"
        assert res["state"] == "ended"
        assert env.be.typed == []
    finally:
        driver.close()

// integrations/pi/test/smoke.test.ts — the env-gated two-binary PTY smoke (P1.M2.T1.S1).
//
// Skipped unless PI_WRAPPER_SMOKE=1 (AGENTS.md + R.7 discipline: the real orchestration —
// dedicated tmux -L socket, isolated HOME/cwd/XDG_RUNTIME_DIR, bounded waits, teardown —
// lives in tests/pi_wrapper_smoke.py, mirroring tests/pi_seam_lab.py). This runner shells
// out to that harness for BOTH binaries and asserts its exit status; each run is bounded by
// the harness's own internal timeouts plus the runner's child timeout.
import * as assert from "node:assert/strict";
import * as child from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import * as url from "node:url";
import test from "node:test";

const here = path.dirname(url.fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "..", "..", "..");
const harness = path.join(repoRoot, "tests", "pi_wrapper_smoke.py");
const venvPython = path.join(repoRoot, ".venv", "bin", "python");
const python = fs.existsSync(venvPython) ? venvPython : "python3";

const binaries = [
	process.env.PI_SMOKE_BIN_UPSTREAM ?? path.join(process.env.HOME ?? "", ".local/bin/pi"),
	process.env.PI_SMOKE_BIN_BOLT ?? path.join(process.env.HOME ?? "", ".local/bin/pi-bolt"),
];

test("two-binary isolated-PTY smoke (mount / preserved behavior / mock peer / invocation / lifecycle)", (t) => {
	if (process.env.PI_WRAPPER_SMOKE !== "1") {
		t.skip("env-gated: set PI_WRAPPER_SMOKE=1 (runs pi + pi-bolt in isolated PTYs)");
		return;
	}
	assert.ok(fs.existsSync(harness), `smoke harness missing: ${harness}`);
	for (const bin of binaries) {
		assert.ok(fs.existsSync(bin), `binary missing: ${bin}`);
		const res = child.spawnSync(python, [harness, "--bin", bin], {
			cwd: repoRoot,
			encoding: "utf8",
			timeout: 240_000,
		});
		assert.equal(
			res.status,
			0,
			`smoke FAILED for ${bin}\n--- stdout ---\n${res.stdout}\n--- stderr ---\n${res.stderr}`,
		);
	}
});

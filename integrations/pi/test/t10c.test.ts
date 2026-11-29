// integrations/pi/test/t10c.test.ts — the env-gated two-binary T10c wrapper (P1.M2.T3.S2).
//
// Mirrors smoke.test.ts's shape: gated behind PI_T10C=1 (AGENTS.md + R.7 discipline — the
// real orchestration lives in tests/pi_t10c_pty.py: private PTYs, isolated HOME/XDG, no
// DISPLAY/tmux/desktop tools, fake native-v1 daemon, bounded teardown). This wrapper shells
// out to that runner for BOTH binaries and asserts each run's exit status + verdict JSON has
// no `fail` scenario (a `blocked` scenario is reported honestly, not silenced — the runner
// exits 0 for blocked, and this test lists it).
import * as assert from "node:assert/strict";
import * as child from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import * as url from "node:url";
import test from "node:test";

const here = path.dirname(url.fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "..", "..", "..");
const runner = path.join(repoRoot, "tests", "pi_t10c_pty.py");
const venvPython = path.join(repoRoot, ".venv", "bin", "python");
const python = fs.existsSync(venvPython) ? venvPython : "python3";

const binaries = [
	process.env.PI_T10C_BIN_UPSTREAM ?? path.join(process.env.HOME ?? "", ".local/bin/pi"),
	process.env.PI_T10C_BIN_BOLT ?? path.join(process.env.HOME ?? "", ".local/bin/pi-bolt"),
];

function runBinary(bin: string): { status: number | null; stdout: string; stderr: string; verdict: unknown } {
	// Bounded scratch for the verdict JSON (RAM-backed /tmp; removed by the caller's tmp
	// cleanup — the runner also tears its own scratch down on every exit path).
	const dir = fs.mkdtempSync(path.join(os.tmpdir(), "t10c-run."));
	const jsonPath = path.join(dir, "verdict.json");
	try {
		const res = child.spawnSync(
			python,
			[runner, "--bin", bin, "--json", jsonPath],
			{
				cwd: repoRoot,
				encoding: "utf8",
				timeout: 600_000, // child timeout (the runner's internal waits are individually bounded)
				env: { ...process.env, PI_T10C: "1" },
			},
		);
		let verdict: unknown = null;
		try {
			verdict = JSON.parse(fs.readFileSync(jsonPath, "utf8"));
		} catch {
			/* the runner prints its table on stdout regardless */
		}
		return { status: res.status, stdout: res.stdout ?? "", stderr: res.stderr ?? "", verdict };
	} finally {
		fs.rmSync(dir, { recursive: true, force: true });
	}
}

test("T10c: Pi + stock Pi-Bolt full scenario matrix in isolated PTYs", (t) => {
	if (process.env.PI_T10C !== "1") {
		t.skip("env-gated: set PI_T10C=1 (runs pi + pi-bolt in isolated PTYs with a fake v1 daemon)");
		return;
	}
	assert.ok(fs.existsSync(runner), `T10c runner missing: ${runner}`);
	for (const bin of binaries) {
		assert.ok(fs.existsSync(bin), `binary missing: ${bin}`);
		const { status, stdout, stderr, verdict } = runBinary(bin);
		const scenarios =
			(verdict as { scenarios?: Array<{ name: string; status: string; reason: string }> })
				?.scenarios ?? [];
		const fails = scenarios.filter((s) => s.status === "fail");
		const blocked = scenarios.filter((s) => s.status === "blocked");
		assert.equal(
			status,
			0,
			`T10c FAILED for ${bin} (${fails.length} fail / ${blocked.length} blocked)\n`
			+ fails.map((s) => `  FAIL ${s.name}: ${s.reason}`).join("\n")
			+ blocked.map((s) => `  BLOCKED ${s.name}: ${s.reason}`).join("\n")
			+ `\n--- stdout ---\n${stdout}\n--- stderr ---\n${stderr}`,
		);
		assert.equal(fails.length, 0, `T10c verdict has fail scenarios for ${bin}: ${JSON.stringify(fails)}`);
		// Honest reporting: blocked scenarios must be NAMED, never silent.
		if (blocked.length > 0) {
			console.warn(`T10c ${bin}: ${blocked.length} blocked scenario(s):`, blocked.map((s) => s.name));
		}
	}
});

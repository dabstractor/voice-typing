# PRP — P1.M1.T2.S1: Rewrite the C2 `first-arm-write-failure` check's PASS condition and messages

## Goal

**Feature Goal**: Fix the validator harness's **stale** e2e check `C2 first-arm-write-failure` in `plan/010_8767744c76e2/validate.sh` (lines 888-900). It was written against the OLD wedge (first arm with an unwritable state dir → rc=1 "daemon closed the connection without replying", phase stuck `loading`, later toggles hang to rc=124). The Issue-1 fix made the desired behavior real: the first arm **succeeds** (in-memory arm; rc=0, reply `listening: on`) even while `$RUN/voice-typing` is `chmod 555`, the daemon stays healthy, and arming works once writable. But the check still passes only if toggle#2 leaves `listening == true` — so with the fix, toggle#2 legitimately toggles OFF and the harness records a **false FAIL against correct behavior** on every run. Rewrite the PASS condition to expect the new behavior (assert from the toggle#1 REPLY and `status` — never the state file, which toggle#1 cannot persist) and rewrite the comment + `bad` message to describe the new failure mode.

**Deliverable**: ONE file edited — `plan/010_8767744c76e2/validate.sh`, lines 888-900 only (comment + PASS condition + `ok`/`bad` messages). Keep: the id `first-arm-write-failure`, the `ok e2e` / `bad e2e` wrappers, the teardown line (900), the sandbox/boot/chmod sequence, and the e2e phase's `>= 50` row gate (:1017). **Do NOT touch** `plan/010_8767744c76e2/validation/validate.sh` (byte-equal run snapshot — verified byte-equal at HEAD), `validation_report.md`, `validation_result.json`, or any product code.

**Success Definition**:
- (a) `bash -n plan/010_8767744c76e2/validate.sh` → clean (syntax).
- (b) The C2 PASS condition is exactly: toggle#1 `rc -eq 0` AND `out` contains `listening: on` AND the post-arm status reports the arm via its FLAGS — `.listening == true && .models_loaded == true && .load_error == ""` (raw-socket `status`, the harness's A3 idiom) — AND the live `phase` is `idle` (loaded, not yet VAD-active; `loading` = wedge regression, `unloaded` = load failed) AND `dalive c2` AND toggle#2 `rc2 -eq 0` AND `lit2 = false` AND zero `Traceback` lines in `$SCRATCH/c2/daemon.log`. The post-arm assertion reads `out`/`ph1` (reply + `vt status`), NOT `st '.listening'`.
- (c) The comment describes the NEW desired behavior (first arm succeeds while unwritable — in-memory arm, no wedge; daemon healthy; arming works once writable); the `bad` message describes THIS failure mode (arm refused / wedge / daemon died / second toggle wrong) with NO rc=124 narrative.
- (d) `git diff --name-only` == `plan/010_8767744c76e2/validate.sh` only; `validation/validate.sh` byte-identical to HEAD; the id, wrappers, teardown line, and the `>= 50` gate are unchanged.
- (e) Verification recorded: static (`bash -n` + a shellcheck pass if available) are required; the live e2e re-run is **strongly recommended** — it is the ONLY check that can catch a wrong phase literal (the defect this subtask removes is exactly that class), so the static gates alone cannot fully prove this fix. Scratch copy containing `.venv`, `VALIDATE_PHASES="e2e" timeout 2400` under a bash-tool timeout ≥ 2700, teardown verified, user's systemd unit untouched. Record WHICH verification was done (static only, or static + live) and, if live, the observed `ph1`/status values.

## User Persona

**Target User**: Everyone who runs the validator harness (the acceptance evidence for the whole plan) — today it reports a false FAIL against correct daemon behavior, which trains readers to distrust the harness.

**Use Case**: A validation run reaches the e2e phase → C2 makes the runtime dir unwritable while disarmed → toggle#1 arms (in-memory) → dir made writable → toggle#2 cleanly toggles off → PASS with a truthful detail string; a REAL regression (arm refused, wedge, or daemon death) → FAIL with a message naming the actual failure.

**Pain Points**: The stale check (a) records false FAILs forever, and (b) its `bad` text still narrates the retired rc=124 wedge — so a future real failure would be mis-described.

## Why

- **The harness is the evidence surface.** `validation_report.md:3-4` names `validate.sh` as the canonical artifact; a permanently red row makes the acceptance record untrustworthy.
- **The bug report's own recommendation**: "Fix the validator harness's C2 `first-arm-write-failure` check so it expects the first arm to SUCCEED with an unwritable state dir (toggle#1 arms, toggle#2 toggles off) instead of expecting a failure+recovery — otherwise every future validation run records a false FAIL against correct behavior."
- **The system_context note pins the mechanics**: `lit2` is `jq -r '.listening' "$STATE"` — from the STATE FILE. toggle#1 (dir unwritable) cannot persist state, so the post-arm assertion must use the toggle#1 reply (`out` carries `listening: on`) and/or `ph1` from `status` (the daemon's live view); toggle#2 runs with the dir writable and IS persisted (`lit2 = false` after a clean toggle-off).
- **Zero product-code risk**: harness-only edit; the snapshot stays as the historical record of the run that produced the current report.

## What

Rewrite lines 888-900 of `validate.sh`: comment → new behavior; PASS → toggle#1 success + healthy daemon + clean toggle-off + no tracebacks; messages → new failure mode. Keep everything structural.

### The contract (exact replacement block)

```bash
    # ---- C2: the runtime dir becomes UNWRITABLE while disarmed, then the user arms (tmpfs
    #          full / XDG_RUNTIME_DIR perms). Desired (post Issue-1 fix): the FIRST arm SUCCEEDS
    #          as an in-memory arm — no wedge, one clean reply — the daemon stays healthy, and
    #          arming keeps working once the dir is writable again. The post-arm assertion reads
    #          the toggle#1 REPLY + `status` (the live view): with the dir unwritable, state.json
    #          cannot be persisted, so the STATE FILE is not a valid source for toggle#1.
    sandbox c2; boot c2 >/dev/null 2>&1; chmod 555 "$RUN/voice-typing"
    out="$(timeout -k 2 12 "$VTCTL" toggle 2>&1)"; rc=$?
    # post-arm truth = the daemon's LIVE status flags (raw socket, the A3 idiom) + its phase.
    # NOT the state file (dir is 555 -> cannot be persisted) and NOT the `listening` PHASE: after a
    # successful arm the phase is `idle` (loaded, awaiting VAD); `listening` is set only by the VAD
    # callbacks, which fire on an explicit `inject vad` that this block deliberately does not do.
    j1="$(timeout -k 5 20 "$PY" -c 'import json,socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(sys.argv[1]); s.sendall((json.dumps({"cmd":sys.argv[2]})+"\n").encode()); print(s.recv(65536).decode().split("\n")[0])' "$SOCK" status 2>&1)"
    arm1="$(printf '%s' "$j1" | jq -r '(.listening == true) and (.models_loaded == true) and (.load_error == "")' 2>/dev/null || echo false)"
    ph1="$(printf '%s' "$j1" | jq -r '.phase // "?"' 2>/dev/null)"; [ "$ph1" = "?" ] && ph1="$(vt status 2>/dev/null | grep '^phase:' | awk '{print $2}')"
    chmod 755 "$RUN/voice-typing"
    out2="$(timeout -k 2 8 "$VTCTL" toggle 2>&1)"; rc2=$?; ph2="$(vt status 2>/dev/null | grep '^phase:' | awk '{print $2}')"; lit2="$(st '.listening')"
    tb2="$(grep -c Traceback "$SCRATCH/c2/daemon.log" 2>/dev/null || true)"
    if [ $rc -eq 0 ] && printf '%s' "$out" | grep -q 'listening: on' \
       && [ "$arm1" = "true" ] && printf '%s' "$ph1" | grep -qxE 'idle' && dalive c2 \
       && [ $rc2 -eq 0 ] && [ "$lit2" = "false" ] && [ "${tb2:-0}" -eq 0 ]; then
      ok e2e first-arm-write-failure "unwritable state at first arm: toggle#1 rc=0 '$(trim "$out" 80)' phase=$ph1 status.listening/models_loaded=true load_error='' (in-memory arm, no wedge); daemon healthy; toggle#2 rc=0 '$(trim "$out2" 80)' phase=$ph2 listening=$lit2 — clean toggle-off once writable; tracebacks=0"
    else
      bad e2e first-arm-write-failure "unwritable state at the FIRST ARM: toggle#1 rc=$rc '$(trim "$out" 90)' phase='$ph1' status.flags_ok='$arm1' (expected rc=0 + 'listening: on' + phase idle + listening/models_loaded true); daemon alive=$(dalive c2 && echo yes || echo NO); after chmod 755 toggle#2 rc=$rc2 '$(trim "$out2" 90)' phase='$ph2' listening='$lit2' (expected rc=0 + listening=false); tracebacks=${tb2:-?} :: $(trim "$(dlog c2 6 | grep -iE 'error|OSError|Permission|Traceback' | head -n 3)" 300)"
    fi
```

Then the existing teardown line (900) follows **unchanged**: `timeout -k 2 8 "$VTCTL" stop >/dev/null 2>&1; p="$(dpid c2)"; kill -TERM "$p" 2>/dev/null; wait_gone c2 8 || { kill -KILL "$p" 2>/dev/null; bad e2e first-arm-teardown "daemon would not exit on SIGTERM after the wedged arm"; }`

### Success Criteria

- [ ] `bash -n validate.sh` clean; `shellcheck -S error validate.sh` (if installed) clean for the edited block.
- [ ] PASS requires toggle#1 `rc=0` + `listening: on` in `out` + `arm1=true` (raw-socket `status`: `.listening && .models_loaded && .load_error==""`) + `ph1 == idle` (exact; `loading`/`unloaded` fail) + `dalive c2` + toggle#2 `rc2=0` + `lit2=false` + `tb2=0`. A regression in ANY leg → FAIL (each leg is in the condition, so each can fail).
- [ ] No `124` / "hangs until the client timeout" / "handler dies silently" wording remains in the C2 block.
- [ ] The id, `ok e2e`/`bad e2e`, teardown line, sandbox/boot/chmod sequence unchanged; the `>= 50` e2e row gate (:1017) unchanged; row count unaffected (still exactly one row from this check).
- [ ] `validation/validate.sh` byte-identical to HEAD (`cmp` clean); `validation_report.md`/`validation_result.json` untouched.
- [ ] Verification type recorded: static gates always; the strongly-recommended live e2e re-run, if performed → `PASS e2e first-arm-write-failure` with the observed `ph1` (= `idle`) and `arm1` (= `true`) in the detail, `ls /tmp/vt-validate.*` showing no leftovers, the user's systemd unit never touched; if skipped, record "static only".

## All Needed Context

### Context Completeness Check

_Pass._ The C2 block (:888-900) is read verbatim, every helper it uses is located (`vt` :632, `vtq` :633, `st` :663, `dpid`/`dalive` :641-642, `dlog` :643, `trim` :74, `ok`/`bad` :80-81, `sandbox` :646-652), the e2e row gate (:1017) and the live-observed post-fix behavior (rc=0, `listening: on`, toggle#2 → `false`) are confirmed, the snapshot is verified byte-equal at HEAD, and the sibling T1.S1 boundary is disjoint (test file only).

### Documentation & References

```yaml
- file: plan/010_8767744c76e2/validate.sh
  why: THE edit site — C2 block :888-900 (comment :888-890; sandbox/chmod/toggle#1 :891-892;
        chmod 755/toggle#2/lit2 :893-895; PASS :896-900). Helpers in scope: vt :632 (timeout-wrapped
        voicectl), st :663 (jq on $STATE — the STATE FILE), dalive/dpid :641-642, dlog :643,
        trim :74 (newline-flatten + cut), ok/bad :80-81 (`note PASS|FAIL e2e ID DETAIL`), sandbox
        :646-652 (sets RUN/STATE/SOCK + XDG_RUNTIME_DIR), boot :654-663. Row gate :1017
        (`rows -ge 50` for e2e). PY/VTCTL :56-57 point at $ROOT/.venv (hence the scratch-copy rule
        for a live re-run).
  pattern: "Mirror the sibling C1 'boot-state-write-failure' block (:878-887) for the ok/bad
            message shape: 'unwritable state at <WHEN>: <observed>; <observed>' + the trim()ed
            daemon-log excerpt in the bad branch."
  gotcha: "`st` reads the STATE FILE — never use it for the toggle#1 post-arm assertion (dir is
            555 then). `grep -c` returns exit 1 on zero matches — guard with `|| true` and default
            `${tb2:-0}` (the C3 block at :908 does exactly this — copy that idiom)."

- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/architecture/system_context.md
  why: 'Validator harness C2 — stale PASS condition' (L40-75): the exact stale condition, the
        post-fix reality (toggle#1 rc=0 'listening: on'), the correct expectation, the state-file
        caveat (L64-68), and the canonical-artifact / snapshot-untouched rule (L69-72).
  critical: "L64-68 is the load-bearing note: assert from the reply + status for toggle#1."

- docfile: plan/010_8767744c76e2/validation_report.md
  why: L36-42 — the ORIGINAL wedge the check was written against (rc=1 'daemon closed the
        connection without replying', phase stuck loading, later toggles rc=124, zero tracebacks).
        Read it so the new `bad` message can be distinguished from the retired narrative.
  critical: "Do NOT edit this file or validation_result.json — they are the record of the run
            that produced the current report."

- docfile: plan/010_8767744c76e2/bugfix/001_9a5d90494062/P1M1T1S1/PRP.md
  why: The PARALLEL item — edits ONLY tests/test_voicectl_session.py (BUG-001 stale test).
        Disjoint file set; no coordination needed beyond not touching each other's files.
```

### Current / Desired tree

```bash
plan/010_8767744c76e2/validate.sh             # ← EDIT lines 888-900 only (C2 comment + PASS + messages)
plan/010_8767744c76e2/validation/validate.sh  # READ-ONLY — byte-equal run snapshot (cmp clean at HEAD; keep it so)
plan/010_8767744c76e2/validation_report.md    # READ-ONLY
plan/010_8767744c76e2/validation_result.json  # READ-ONLY
# No product code (voice_typing/, tests/) — the daemon behavior is correct.
```

### Known Gotchas

```python
# CRITICAL #1 — ASSERT TOGGLE#1 FROM THE REPLY + STATUS, NEVER THE STATE FILE. With the dir at
# 555, toggle#1 cannot persist state.json, so `st '.listening'` is stale/absent for it. `out`
# carries 'listening: on' and `ph1` (from `vt status`) is the daemon's live phase. Only toggle#2
# (dir writable) may be asserted via the state file (`lit2 = false`).

# CRITICAL #2 — EVERY LEG MUST BE ABLE TO FAIL. Keep rc, 'listening: on', ph1, dalive, rc2, lit2,
# and tb2 ALL inside the single PASS condition (as in the contract block). Do not split into
# multiple `ok` rows (that would change the e2e row count and the `>= 50` gate's arithmetic) and
# do not drop a leg to "simplify" — each leg is a distinct regression (arm refused / wrong reply /
# phase wrong / daemon died / toggle#2 refused / toggle#2 wrong / traceback).

# CRITICAL #3 — GUARD `tb2` AS DEFENSIVE HYGIENE. The harness runs `set -u -o pipefail` (:52) —
# there is NO `-e`, and `grep -c` prints `0` on zero matches, so a bare `tb2="$(grep -c …)"` would
# NOT abort. Keep `|| true` + `${tb2:-0}` anyway (the C3 idiom at :908): it also covers a MISSING
# daemon.log, where grep exits 2 and prints NOTHING (leaving tb2 empty -> the `${tb2:-0}` default
# is what makes the `-eq 0` leg sane). Under `set -u` an unset tb2 would otherwise abort the block.

# CRITICAL #4 — KEEP THE ROW COUNT. Exactly ONE `ok e2e first-arm-write-failure` row on success and
# ONE `bad e2e first-arm-write-failure` row on failure (plus the existing optional
# `first-arm-teardown` bad row). The e2e phase must still record >= 50 rows (:1017) — adding rows
# here would shift the gate's meaning; removing the check would trip e2e-incomplete.

# CRITICAL #5 — SNAPSHOT + REPORT ARE HISTORY. `validation/validate.sh` is byte-equal to HEAD
# (verified). Do not "sync" it to the new check — it is the exact script that produced the current
# validation_report.md / validation_result.json. A future full re-run will regenerate a fresh
# snapshot; that is P1.M5.T1.S1's sweep, not this subtask.

# GOTCHA #6 — FULL PATHS + DUAL TIMEOUTS (AGENTS.md). Static: `bash -n` (instant). Live re-run
# (OPTIONAL): copy the checkout to a bounded scratch dir that CONTAINS .venv (the harness resolves
# PY/VTCTL from $ROOT/.venv), run `VALIDATE_PHASES="e2e" timeout 2400 bash validate.sh` from that
# scratch root under a bash-tool timeout well above 2400 (≥ 2700), never foreground the daemon
# yourself (the harness boots its own scripted fake daemon with setsid + a teardown trap), do NOT
# stop/restart the user's live systemd unit (the e2e phase uses private runtime dirs +
# backend=null), and afterwards verify teardown: `ls /tmp/vt-validate.*` → no leftovers; remove the
# scratch copy.

# CRITICAL #9 — THE ARMED PHASE IS `idle`, NOT `listening`. daemon.py sets `loading` during the
# arm (:1809) and `idle` on a successful load (:1881: models resident, mic open, awaiting VAD);
# the `listening` PHASE is set ONLY by the VAD callbacks (`on_vad_detect_start`, :910/:916), which
# the harness's ScriptHost emits only on an explicit `inject vad listening` (the main journey does
# so at :698 BEFORE `phase_is listening`). C2 has no inject, so on CORRECT behavior ph1 = `idle`
# (never `listening`; `armed` is not a phase word anywhere). Asserting `listening|armed` would
# false-FAIL every run — the exact defect this item removes. Assert the ARM from the status FLAGS
# (`.listening && .models_loaded && !load_error`, raw socket — the A3 idiom at :685) and the phase
# as exact `idle` (`loading` = wedge regression; `unloaded` = load failed). After toggle#2 the
# phase is `idle` too (daemon.py:2699) — reported in the detail, not asserted. Do not conflate the
# status FLAG `listening: true` (= armed) with the lifecycle PHASE `listening` (= VAD active).
# A static grep CANNOT catch a wrong phase literal — that is why the live re-run is strongly recommended and its done/skipped status MUST be recorded.
```

## Implementation Blueprint

### Data models and structure

None. A bash harness block: one `if` condition over captured variables (`rc`, `out`, `ph1`, `rc2`, `out2`, `ph2`, `lit2`, `tb2`) and two `note` rows.

### Tasks

```yaml
Task 1: READ + CONFIRM — the block, the helpers, and the phase vocabulary
  - Re-read validate.sh :888-900 and the helper lines :632-665 (verbatim above). Grep the harness
    for the status idioms: the raw-socket `status` JSON at :685 (A3 protocol-status) and the
    `.listening`/`.models_loaded` jq checks at :695/:734 — and confirm from daemon.py (:1809
    loading → :1881 idle on success) that the post-arm PHASE is `idle` (the `listening` phase
    needs an `inject vad`, which C2 does not do). Assert flags via the raw-socket status + the
    phase as exact `idle`.
  - Confirm `cmp plan/010_8767744c76e2/validate.sh plan/010_8767744c76e2/validation/validate.sh`
    is clean BEFORE editing (so the post-edit cmp proves you left the snapshot alone).

Task 2: EDIT validate.sh :888-900 — replace the comment + PASS condition + messages with the
  contract block (What section). Keep the teardown line (:900) byte-identical. Keep id/wrappers.
  - The PASS condition: rc=0 ∧ 'listening: on' ∈ out ∧ arm1=true (raw-socket status:
    `.listening && .models_loaded && .load_error==""`) ∧ ph1 == idle (exact) ∧ dalive c2 ∧ rc2=0 ∧
    lit2=false ∧ tb2=0. (`tb2` captured with `|| true`, defaulted `${tb2:-0}` — defensive hygiene.)
  - `ok` detail: observed rc/out/ph1 for toggle#1 (in-memory arm), daemon healthy, rc2/out2/ph2/
    lit2 for toggle#2 (clean toggle-off once writable), tracebacks=0.
  - `bad` detail: each observed value with its expectation inline + daemon alive yes/NO + the
    trim()ed error-ish daemon-log tail (grep 'error|OSError|Permission|Traceback'). NO 124 text.

Task 3: VALIDATE — static gates (required) + the strongly-recommended live e2e re-run (record which was done + observed values)
  - bash -n plan/010_8767744c76e2/validate.sh                       → clean
  - shellcheck -S error plan/010_8767744c76e2/validate.sh 2>/dev/null || true   # if installed
  - grep -nE '124|hangs until|handler dies silently' validate.sh | grep -i 'first-arm'  → no hits in C2
  - cmp validate.sh validation/validate.sh                            → "differ" (expected now; snapshot untouched)
    git diff --quiet plan/010_8767744c76e2/validation/validate.sh plan/010_8767744c76e2/validation_report.md plan/010_8767744c76e2/validation_result.json && echo snapshot/report untouched
  - STRONGLY RECOMMENDED live re-run (the only check that can catch a wrong phase literal): scratch copy
    containing .venv → `VALIDATE_PHASES="e2e" timeout 2400 bash validate.sh` (bash-tool timeout
    ≥ 2700) → the results file shows `PASS e2e first-arm-write-failure` with `phase=idle` and the
    status flags true in the detail; `ls /tmp/vt-validate.*` → no leftovers; rm -rf the scratch
    copy. If skipped, record "static only — live re-run not performed" in the subtask result.
  - Commit msg if asked: "P1.M1.T2.S1: validator C2 first-arm-write-failure expects first-arm
    success with an unwritable state dir (post Issue-1 fix) — reply/status asserted, not state file".
```

### Integration Points

```yaml
UPSTREAM — the Issue-1 fix (validation round, landed at HEAD e061ffa): makes the first arm an
  in-memory success; this check is what proves it from now on.
SIBLING — P1.M1.T1.S1 (parallel): tests/test_voicectl_session.py only. Disjoint.
DOWNSTREAM — P1.M5.T1.S1 (final verification sweep) re-runs the harness; with this fix the e2e
  phase should record 60 PASS / 0 FAIL (was 59/1). The sweep regenerates a fresh snapshot then.
UNCHANGED: validation/validate.sh (byte-equal snapshot), validation_report.md,
  validation_result.json, all product code, the e2e row gate (:1017).
```

## Validation Loop

> No pipeline checks are configured (no .prd/checks.json); the orchestrator's post-exit gate is the required check. Foreground checks below are the implementing agent's own loop.

```bash
cd /home/dustin/projects/voice-typing
V=plan/010_8767744c76e2/validate.sh
# L1 syntax + static (REQUIRED)
bash -n "$V" && echo "L1a PASS: bash -n clean"
command -v shellcheck >/dev/null && shellcheck -S error "$V" && echo "L1b PASS: shellcheck (errors) clean" || echo "L1b shellcheck skipped/clean"
# L2 the condition can fail on every leg + no retired narrative — LINE-NUMBER-INDEPENDENT: scan
#    from the C2 marker to the C3 marker (the replacement block is ~25 lines; it shifts line numbers)
C2B="$(awk '/---- C2:/{f=1} /---- C3:/{f=0} f' "$V")"
printf '%s' "$C2B" | grep -q "grep -q 'listening: on'" && printf '%s' "$C2B" | grep -q '"$arm1" = "true"' \
  && printf '%s' "$C2B" | grep -q "grep -qxE 'idle'" && printf '%s' "$C2B" | grep -q "dalive c2" \
  && printf '%s' "$C2B" | grep -q '"$lit2" = "false"' && printf '%s' "$C2B" | grep -qE 'tb2.*-eq 0' \
  && echo "L2a PASS: all 7 legs present (reply, arm1 flags, phase idle, alive, rc2, lit2, tb2)" || echo "L2a FAIL: a leg is missing"
printf '%s' "$C2B" | grep -nE '124|hangs until|handler dies silently|listening\|armed' && echo "L2b FAIL: retired narrative / wrong phase regex" || echo "L2b PASS: none"
printf '%s' "$C2B" | grep -c 'first-arm-write-failure'      # expect 2 (one ok, one bad)
[ "$(printf '%s' "$C2B" | grep -c 'first-arm-write-failure')" -eq 2 ] && echo "L2c PASS" || echo "L2c FAIL: row count moved"
grep -n 'rows" -ge 50' "$V"                                              # gate :1017 still present
# L3 scope
git diff --name-only | grep -vxE 'plan/010_8767744c76e2/validate.sh' && echo "L3 FAIL: out-of-scope file" || echo "L3 PASS: only validate.sh"
git diff --quiet plan/010_8767744c76e2/validation/validate.sh plan/010_8767744c76e2/validation_report.md plan/010_8767744c76e2/validation_result.json \
  && echo "L3 PASS: snapshot/report/result untouched" || echo "L3 FAIL: history touched"
# L4 strongly-recommended live re-run (see GOTCHA #6) — the only check for a correct phase literal.
#   The harness writes $RESULTS="$SCRATCH/results.tsv" (validate.sh:67; $SCRATCH = the /tmp/vt-validate.*
#   mktemp dir), rows are SEV<TAB>PHASE<TAB>ID<TAB>DETAIL, and it also prints "[PASS] e2e first-arm-write-failure — <detail>".
cp -a /home/dustin/projects/voice-typing /tmp/vt-scratch && cd /tmp/vt-scratch \
  && VALIDATE_PHASES="e2e" timeout 2400 bash plan/010_8767744c76e2/validate.sh 2>&1 | tee /tmp/vt-scratch/e2e.log
grep -P '^PASS\te2e\tfirst-arm-write-failure' /tmp/vt-validate.*/results.tsv || echo "L4 FAIL: C2 not PASS"
grep -E '^\[PASS\] e2e first-arm-write-failure' /tmp/vt-scratch/e2e.log                  # console twin (phase=idle in detail)
ls /tmp/vt-validate.* 2>/dev/null && echo "L4 NOTE: leftovers — harness trap failed" || echo "L4 PASS: teardown clean"
rm -rf /tmp/vt-scratch
```

## Final Validation Checklist

### Technical Validation
- [ ] L1: `bash -n` clean; shellcheck (if present) no errors in the block.
- [ ] L2: all 7 legs (`rc`, `listening: on`, `arm1=true` status flags, `ph1 == idle` exact, `dalive`, `rc2`, `lit2=false`, `tb2=0`) in ONE PASS condition; no rc=124/"hangs until"/"handler dies silently" text and NO `listening|armed` phase regex; 2 `first-arm-write-failure` rows (ok+bad); `>= 50` gate intact.
- [ ] L3: only `validate.sh` changed; snapshot/report/result untouched (git diff --quiet).
- [ ] L4 (strongly recommended; record done/skipped): live e2e re-run → `PASS e2e first-arm-write-failure` with `phase=idle` + status flags true observed in the detail; `/tmp/vt-validate.*` empty afterwards; user's systemd unit never touched.

### Feature Validation
- [ ] toggle#1 asserted from the reply + raw-socket `status` FLAGS (`.listening && .models_loaded && !load_error`) + exact phase `idle` (never `st`, never the `listening` phase); toggle#2 asserted `lit2=false` (state file, dir writable); `ph2` reported only.
- [ ] `tb2` guarded (`|| true`, `${tb2:-0}`) as defensive hygiene (harness is `set -u -o pipefail`, no `-e`; the guard covers a missing daemon.log).
- [ ] Teardown line, id, wrappers, sandbox/boot/chmod sequence unchanged; exactly one row per outcome.

### Code Quality Validation
- [ ] Comment states the post-fix desired behavior (in-memory arm, no wedge, healthy daemon, arming works once writable) and WHY the state file is not used for toggle#1.
- [ ] Messages follow the C1 sibling shape (observed values + expectations + trim()ed log tail).
- [ ] No product code; no snapshot edits.

### Documentation & Deployment
- [ ] No docs (harness is not user-facing; its inline comment is the doc). Verification type (static / static+live) recorded in the result.

## Anti-Patterns to Avoid

- ❌ Don't assert toggle#1 via `st '.listening'` — the dir is 555; state.json cannot be written (CRITICAL #1).
- ❌ Don't drop a leg from the PASS condition or split it into extra rows — every regression must be able to fail, and the e2e row count/`>= 50` gate must not move (CRITICAL #2/#4).
- ❌ Don't leave `tb2` unguarded (defensive hygiene under `set -u`; covers a missing daemon.log) (CRITICAL #3).
- ❌ Don't keep the rc=124 / "hangs until the client timeout" / "handler dies silently" narrative — that wedge is retired; the `bad` text must name the current failure modes.
- ❌ Don't edit `validation/validate.sh`, `validation_report.md`, or `validation_result.json` (CRITICAL #5), and don't touch product code or tests (T1.S1 owns the test file).
- ❌ Don't run the live harness from the real checkout root, foreground a daemon, or stop/restart the user's systemd unit — scratch copy, dual timeouts, teardown verified (GOTCHA #6).
- ❌ Don't assert the `listening` PHASE for the post-arm state — it is `idle` until a VAD event; the arm is proven by the status FLAGS. Don't conflate the flag `listening: true` with the phase `listening` (CRITICAL #9). Don't skip the live re-run without recording "static only" — no static check can catch a wrong phase literal.

## Confidence Score

**9.5/10** — a single-block harness edit with the current block, every helper, the live-observed post-fix values, the state-file caveat, and the row-count gate all verified verbatim; the replacement block is copy-ready and every leg of the PASS condition is independently failable. The −0.5 is the exact armed-phase literal the fake daemon prints (resolved by a one-line grep at implementation time via GOTCHA #7) and the live e2e re-run, which is strongly recommended (not required) because it is the only check able to catch a wrong phase literal — the PRP requires recording whether it was performed.

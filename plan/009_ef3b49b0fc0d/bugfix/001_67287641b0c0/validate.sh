#!/usr/bin/env bash
# validate.sh — comprehensive validation of the voice-typing checkout (temporary; deleted after validation).
#
# Phases (only tooling that actually exists in the repo is run):
#   0 preflight + isolation        4 unit tests   (pytest per file, node --test, Neovim Lua gate)
#   1 lint (ruff, INFORMATIONAL)   5 E2E          (real daemon on a PRIVATE socket + real `voicectl`,
#   2 typecheck (tsc)                             raw owner/recovery journeys, REAL Neovim on a PTY,
#   3 style (none configured)                    streaming property oracle, config fuzz, real-GPU T8)
#
# DISCIPLINE (AGENTS.md): every non-trivial command runs under an inner GNU `timeout`; the caller
# supplies the outer one:   VT_PHASES="0,1,2,3,4,5" timeout 2400 ./validate.sh
# The live systemd daemon is NEVER contacted: every daemon built here listens on a private socket
# under a private XDG_RUNTIME_DIR (fake recorder host, no-op typing backend, fake feedback, a
# subprocess tripwire) — nothing can reach the desktop, the microphone, the clipboard or the GPU
# except the opt-in T8 harness, which uses the repo's own WAV fixtures.
# Scratch lives in ONE mktemp dir on the RAM-backed /tmp (small files, bounded by design) and is
# removed on exit. This script writes nothing into the checkout.
set -u
ROOT="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d /tmp/vt-validate.XXXXXX)"
PY="$ROOT/.venv/bin/python"
export VT_REPO="$ROOT" VT_WORK="$WORK" PYTHONDONTWRITEBYTECODE=1
# SAFETY: the WHOLE script runs under a PRIVATE runtime dir, so no stray client can ever reach the
# operator's live daemon (its control socket lives under the real $XDG_RUNTIME_DIR).
mkdir -p "$WORK/xdg-live-decoy" "$WORK/bin"
export XDG_RUNTIME_DIR="$WORK/xdg-live-decoy"
PATH="$WORK/bin:$PATH"   # guard stubs first: a bare `voicectl` can only fail loudly (never exec'd on)
printf '#!/bin/sh\necho "validate.sh: refusing to run the PATH voicectl (use ctl() on the private daemon)" >&2\nexit 99\n' > "$WORK/bin/voicectl"; chmod +x "$WORK/bin/voicectl"
PASS=0; FAIL=0; FAILED=()
ok()   { PASS=$((PASS + 1)); echo "PASS  $*"; }
ko()   { FAIL=$((FAIL + 1)); FAILED+=("$*"); echo "FAIL  $*"; }
note() { echo "NOTE  $*"; }
want() { case ",${VT_PHASES:-0,1,2,3,4,5}," in *",$1,"*) return 0;; *) return 1;; esac; }
absorb() {  # read probe output: count PASS lines quietly, surface FAIL/NOTE/SUMMARY lines
  local p=0 label="$1"
  while IFS= read -r line; do
    case "$line" in
      "E2E PASS "*) p=$((p + 1)); PASS=$((PASS + 1));;
      "E2E FAIL "*) ko "$label: ${line#E2E FAIL }";;
      "E2E NOTE"*) note "$label: ${line#E2E NOTE }";;
      "E2E SUMMARY"*) echo "      $line";;
      *"Traceback"*|*"Error:"*) ko "$label: probe crashed: $line";;
    esac
  done
  [ "$p" -gt 0 ] && echo "      ($label: $p checks passed)"
}
DPID=""; RT=""; FIFO=""; ORIG_XDG="$XDG_RUNTIME_DIR"   # the private runtime dir of THIS script
probe() {  # $1 label, rest = command -> output file -> absorb in the MAIN shell (counters survive)
  local label="$1"; shift
  timeout 240 "$@" > "$WORK/probe.out" 2>&1
  absorb "$label" < "$WORK/probe.out"
}
start_daemon() {  # $1 name, $2 streaming 0|1  -> sets RT/FIFO/DPID, exports XDG_RUNTIME_DIR
  RT="$WORK/rt_$1"; FIFO="$WORK/fifo_$1"
  rm -rf "$RT" "$FIFO"; mkdir -p "$RT/voice-typing"; mkfifo "$FIFO"
  VT_STREAMING="${2:-0}" "$PY" "$WORK/hermetic_daemon.py" "$RT" "$FIFO" </dev/null >"$WORK/daemon_$1.log" 2>&1 &
  DPID=$!
  local i; for i in $(seq 1 150); do grep -q READY "$WORK/daemon_$1.log" 2>/dev/null && break; kill -0 "$DPID" 2>/dev/null || break; sleep 0.1; done
  grep -q READY "$WORK/daemon_$1.log" 2>/dev/null || { ko "hermetic daemon '$1' failed to start"; return 1; }
  export XDG_RUNTIME_DIR="$RT"
}
stop_daemon() {
  [ -n "$DPID" ] && { touch "$RT/stop"; local i; for i in $(seq 1 60); do kill -0 "$DPID" 2>/dev/null || break; sleep 0.1; done
    kill "$DPID" 2>/dev/null; wait "$DPID" 2>/dev/null; }
  DPID=""
  if [ -n "$ORIG_XDG" ]; then export XDG_RUNTIME_DIR="$ORIG_XDG"; else unset XDG_RUNTIME_DIR; fi
}
say() {  # one launcher command; echoes the launcher's ack
  printf '%s\n' "$1" > "$FIFO"
  local i a=""; for i in $(seq 1 400); do [ -f "$RT/ack" ] && break; sleep 0.02; done
  a=$(cat "$RT/ack" 2>/dev/null); rm -f "$RT/ack"; printf '%s' "$a"
}
ctl() { XDG_RUNTIME_DIR="$RT" timeout 30 "$ROOT/.venv/bin/voicectl" "$@" 2>&1; }
typed_screen() { timeout 20 "$PY" -c 'import json,sys; print("".join(json.load(open(sys.argv[1]))["typed"]), end="")' "$RT/dump.json"; }
cleanup() { stop_daemon; rm -rf "$WORK"; }
trap cleanup EXIT INT TERM
mkdir -p "$WORK/bin"
echo "== voice-typing validation @ $(git -C "$ROOT" rev-parse --short HEAD 2>/dev/null || echo '?') ($(date -u +%FT%TZ)) =="

# ---------------------------------------------------------------- embedded helpers (hermetic)
cat > "$WORK/hermetic_daemon.py" <<'__VT_HELPER_EOF__'
#!/usr/bin/env python3
"""VALIDATION SCRATCH (deleted with /tmp/vt-val.*): the PRODUCTION daemon + ControlServer
in their own process on a PRIVATE socket. Same hermetic construction the repo's own tests use
(tests/test_native_socket.py::_build_env): fake recorder host, recording (no-op) typing backend,
fake feedback, ducking off, private state file, and a subprocess tripwire — nothing can reach the
desktop, the real daemon, or the GPU. REAL clock/timers (a real process). Self-watchdog 240 s.

FIFO (one command per line):  say <text> | partial <text> | seed <n_words> | dump | quit
"""
import dataclasses, json, os, subprocess, sys, threading, time

REPO = os.environ["VT_REPO"]
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))


def _no_subprocess(*a, **k):
    raise AssertionError("subprocess reached in the hermetic validation daemon")


subprocess.run = _no_subprocess
subprocess.Popen = _no_subprocess
subprocess.check_output = _no_subprocess

import logging  # noqa: E402
logging.basicConfig(level=logging.INFO, format="%(relativeCreated)6d ms %(levelname)s %(name)s: %(message)s", stream=sys.stderr)
import voice_typing.daemon as vtd  # noqa: E402
from voice_typing.config import VoiceTypingConfig  # noqa: E402
from conftest import hermetic_cfg  # noqa: E402
import test_daemon as td  # noqa: E402
from test_native_lifecycle import _BHost, _ev  # noqa: E402
from voice_typing.recorder_host import _CaptureBoundary  # noqa: E402


class RecBackend:
    """Records what the daemon would TYPE; types nothing."""

    def __init__(self):
        self.typed = []
        self.backspaces = 0

    def type_text(self, text):
        self.typed.append(text)

    def press_backspace(self, n):
        self.backspaces += n


rt, fifo = sys.argv[1], sys.argv[2]
streaming = os.environ.get("VT_STREAMING", "0") == "1"
cfg = hermetic_cfg(VoiceTypingConfig(), state_file=os.path.join(rt, "state.json"))
cfg = dataclasses.replace(cfg, output=dataclasses.replace(cfg.output, streaming=streaming))
fb = td._DaemonFakeFeedback()
be = RecBackend()
d = vtd.VoiceTypingDaemon(
    cfg, fb, backend=be, host_factory=lambda *a, **k: _BHost(*a, **k), mic_prober=td._ok_probe
)
srv = vtd.ControlServer(
    d, socket_path=os.path.join(rt, "voice-typing", "control.sock"), accept_timeout=0.05
)
srv.start()
sys.stdout.write("READY\n")
sys.stdout.flush()

uid = [0]
inflight = [None]  # the utterance id of the in-flight utterance (drain verdict matches the boundary)


def serve():
    while True:
        with open(fifo, "rb", 0) as f:
            for raw in f:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                cmd, _, arg = line.partition(" ")
                try:
                    if cmd == "say":
                        uid[0] += 1
                        host = d._host
                        if host is not None:
                            host.relay_event = _ev(inflight[0] or uid[0], arm=host.arm_seq)
                        d.on_final(arg)
                        if d._drain:
                            d._complete_drain()  # run() does this right after text() returns the final
                        ack = "said"
                    elif cmd == "partial":
                        d.on_partial(arg)
                        ack = "partial"
                    elif cmd == "seed":
                        sr = d._session_recovery
                        sr.open_session()
                        sr.note_final(" ".join(f"word{i}" for i in range(int(arg))))
                        sr.close_session()
                        ack = "seeded"
                    elif cmd == "inflight":  # an utterance is "in flight" (production: run() inside recorder.text())
                        host = d._host
                        if host is not None:
                                                        host.relay_event = _ev(7, arm=host.arm_seq)
                        inflight[0] = (inflight[0] or 0) + 1
                        if host is not None:
                            host.capture_boundary = _CaptureBoundary(3, host.arm_seq, 1, inflight[0])
                        d._text_in_flight.set()
                        ack = "inflight"
                    elif cmd == "unflight":
                        d._text_in_flight.clear()
                        ack = "unflight"
                    elif cmd == "threads":
                        with open(os.path.join(rt, "threads.txt"), "w") as t:  # bounded: tiny
                            t.write("\n".join(sorted(x.name for x in threading.enumerate())))
                        ack = ",".join(sorted(x.name for x in threading.enumerate() if x.name.startswith("owner")))
                    elif cmd == "blockers":
                        n = d._native
                        ack = ("arming=%s loading=%s listening=%s drain=%s native_live=%s stage=%s pending=%s in_flight=%s" % (
                            d._arming, d._loading, d._listening.is_set(), d._drain, (n is not None and n.live),
                            getattr(n, "stage", None), getattr(d, "_final_pending", None), d._text_in_flight.is_set()))
                    elif cmd == "dump":
                        with open(os.path.join(rt, "dump.json"), "w") as out:  # bounded: tiny
                            json.dump({"typed": be.typed, "backspaces": be.backspaces}, out)
                        ack = "dumped"
                    elif cmd == "status":
                        with open(os.path.join(rt, "status.json"), "w") as out:  # bounded: tiny
                            json.dump(d.status_snapshot(), out, default=str)
                        ack = "status"
                    elif cmd == "quit":
                        os._exit(0)
                    else:
                        ack = "unknown"
                except Exception as exc:  # report, never die
                    ack = f"error: {type(exc).__name__}: {exc}"
                with open(os.path.join(rt, "ack"), "w") as a:  # bounded: one short line
                    a.write(ack + "\n")


threading.Thread(target=serve, daemon=True).start()
threading.Timer(240.0, lambda: os._exit(3)).start()  # self-watchdog
stop = os.path.join(rt, "stop")
while not os.path.exists(stop):
    time.sleep(0.05)
os._exit(0)

__VT_HELPER_EOF__
cat > "$WORK/e2e_nvim_pty.lua" <<'__VT_HELPER_EOF__'
-- VALIDATION SCRATCH (deleted with /tmp/vt-val.*): timer-driven REAL-Neovim journey (runs inside a
-- PTY-attached nvim, so Insert mode is REAL). Talks to the REAL hermetic daemon through the REAL
-- plugin (setup(), client, transport, splice). Results -> $VT_RT/nvres.json ; done -> $VT_RT/nvdone
local fifo, rt = os.getenv("VT_FIFO"), os.getenv("VT_RT")
vim.opt.rtp:prepend(os.getenv("VT_REPO") .. "/integrations/neovim")
local R = { pass = 0, fail = 0, lines = {} }
local function check(name, cond, detail)
  if cond then
    R.pass = R.pass + 1
  else
    R.fail = R.fail + 1
  end
  R.lines[#R.lines + 1] = (cond and "PASS " or "FAIL ") .. name .. " " .. (detail or "")
end
local function finish()
  local f = assert(io.open(rt .. "/nvres.json", "w"))
  f:write(vim.fn.json_encode({ pass = R.pass, fail = R.fail, lines = R.lines }))
  f:close()
  local d = assert(io.open(rt .. "/nvdone", "w"))
  d:write("1\n")
  d:close()
end
local function poll(pred, ms, on_ok, on_fail)
  local t0 = vim.uv.hrtime()
  local function tick()
    local ok, r = pcall(pred)
    if ok and r then
      return on_ok()
    end
    if (vim.uv.hrtime() - t0) / 1e6 > ms then
      return (on_fail or function() end)(r)
    end
    vim.defer_fn(tick, 25)
  end
  vim.defer_fn(tick, 25)
end
local function later(ms, fn)
  vim.defer_fn(fn, ms)
end
local function tell(cmd)
  local f = assert(io.open(fifo, "w"))
  f:write(cmd .. "\n")
  f:close()
end
local function mark(name)
  local f = assert(io.open(rt .. "/" .. name, "w"))
  f:write("1\n")
  f:close()
end
local function gone(name)
  os.remove(rt .. "/" .. name)
end
local function line()
  return vim.api.nvim_get_current_line()
end
local function mode()
  return vim.api.nvim_get_mode().mode
end
local function phase(a)
  local st = a.state()
  return tostring(st and st.phase)
end
local ok, vt = pcall(require, "voice_typing")
if not ok then
  check("require voice_typing", false, tostring(vt))
  return finish()
end
local seen = { start = 0, ended = {}, loss = {}, err = {}, refused = 0, notes = {} }
local orig_notify = vim.notify
vim.notify = function(msg, lvl, opts) -- capture what the USER would see
  seen.notes[#seen.notes + 1] = tostring(msg)
  return orig_notify(msg, lvl, opts)
end
local actions = vt.setup({
  deps = {
    callbacks = {
      on_start = function()
        seen.start = seen.start + 1
      end,
      on_end = function(i)
        seen.ended[#seen.ended + 1] = tostring(i and (i.reason or i.hint) or i)
      end,
      on_loss = function(i)
        seen.loss[#seen.loss + 1] = tostring(i and (i.reason or i.hint) or i)
      end,
      on_error = function(e)
        seen.err[#seen.err + 1] = tostring(e)
      end,
      on_refused = function()
        seen.refused = seen.refused + 1
      end,
    },
  },
})
check("setup registers :VoiceTyping", vim.api.nvim_get_commands({}).VoiceTyping ~= nil)
local function journeyA()
  check("A: editor is in a REAL Insert session", mode() == "i", "mode=" .. mode())
  vim.api.nvim_buf_set_lines(0, 0, -1, false, { "pre " })
  vim.api.nvim_win_set_cursor(0, { 1, 4 })
  local seq0 = vim.fn.undotree().seq_last
  local started = actions.start()
  check("A: start() from Insert pins and connects", started == true, tostring(started))
  poll(function()
    return phase(actions) == "listening"
  end, 15000, function()
    check("A: session reaches listening", true)
    tell("say Hello from neovim.")
    poll(function()
      return line():find("Hello from neovim.", 1, true) ~= nil
    end, 10000, function()
      local seq1 = vim.fn.undotree().seq_last
      local line1 = line()
      check("A: final 1 spliced after the caret text", line1:sub(1, 4) == "pre ", vim.inspect(line1))
      check("A: final 1 is ONE undo entry", seq1 == seq0 + 1, "seq_last " .. seq0 .. " -> " .. seq1)
      tell("say Second sentence.")
      poll(function()
        return line():find("Second sentence.", 1, true) ~= nil and vim.fn.undotree().seq_last == seq1 + 1
      end, 10000, function()
        local line2 = line()
        check("A: final 2 is ONE more undo entry and keeps final 1", line2:sub(1, #line1) == line1, vim.inspect(line2))
        vim.cmd([[VoiceTyping stop]])
        poll(function()
          return phase(actions) == "ended" or phase(actions) == "idle"
        end, 12000, function()
          check("A: :VoiceTyping stop ends the session", true)
          check("A: ended normally (stopped), never a loss", #seen.ended == 1 and seen.ended[1]:find("stopped") ~= nil and #seen.loss == 0, "ended=" .. vim.inspect(seen.ended) .. " loss=" .. vim.inspect(seen.loss))
          check("A: Stop kept the editor in Insert", mode() == "i", "mode=" .. mode())
          check("A: Start fired once", seen.start == 1, "start=" .. seen.start)
          R.line2 = line2
          R.line1 = line1
          mark("want-undo")
          poll(function()
            return vim.fn.filereadable(rt .. "/undo1") == 1
          end, 15000, function()
            gone("undo1")
            local u1 = line()
            check("A: ONE real Undo removes exactly the last final", u1 == R.line1, vim.inspect(u1) .. " vs " .. vim.inspect(R.line1))
            mark("want-undo2")
            poll(function()
              return vim.fn.filereadable(rt .. "/undo2") == 1
            end, 15000, function()
              gone("undo2")
              check("A: a second Undo restores the pre-dictation text", line() == "pre ", vim.inspect(line()))
              return journeyB()
            end, function()
              check("A: undo2 handshake", false, "timeout")
              return finish()
            end)
          end, function()
            check("A: undo1 handshake", false, "timeout")
            return finish()
          end)
        end, function()
          check("A: :VoiceTyping stop ends the session", false, "phase=" .. phase(actions))
          return finish()
        end)
      end, function()
        check("A: final 2 spliced", false, vim.inspect(line()))
        return finish()
      end)
    end, function()
      check("A: final 1 spliced", false, vim.inspect(line()))
      return finish()
    end)
  end, function()
    check("A: session reaches listening", false, "phase=" .. phase(actions))
    return finish()
  end)
end
local function in_insert(fn)
  vim.cmd([[startinsert]])
  poll(function()
    return mode() == "i"
  end, 5000, fn, function()
    check("enter Insert", false, "mode=" .. mode())
    finish()
  end)
end
function journeyB()
  vim.api.nvim_buf_set_lines(0, 0, -1, false, { "b " })
  vim.api.nvim_win_set_cursor(0, { 1, 2 })
  in_insert(function()
    check("B: start()", actions.start() == true)
    poll(function()
      return phase(actions) == "listening"
    end, 15000, function()
      vim.cmd([[VoiceTyping cancel]])
      poll(function()
        return phase(actions) == "ended" or phase(actions) == "idle"
      end, 8000, function()
        check("B: cancel ends the session promptly", true)
        tell("say this must never be typed")
        later(700, function()
          check("B: nothing typed after cancel", line() == "b ", vim.inspect(line()))
          check("B: cancel is not a loss", #seen.loss == 0, vim.inspect(seen.loss))
          vim.api.nvim_buf_set_lines(0, 0, -1, false, { "c " })
          vim.api.nvim_win_set_cursor(0, { 1, 2 })
          in_insert(function()
            check("C: start()", actions.start() == true)
            poll(function()
              return phase(actions) == "listening"
            end, 15000, function()
              check("C: session listening", true)
              mark("want-esc") -- the PTY parent sends a REAL Escape keystroke
              poll(function()
                return (#seen.loss >= 1 or seen.ended[#seen.ended] == "target_lost") and mode() ~= "i"
              end, 8000, function()
                check("C: InsertLeave ends the session as target_lost", seen.ended[#seen.ended] == "target_lost", vim.inspect(seen.ended))
                check("C: nothing typed in C", line() == "c ", vim.inspect(line()))
                R.lines[#R.lines + 1] = "NOTE user-visible notices: " .. vim.inspect(seen.notes)
                local refused = actions.start()
                check("D: start() from Normal is refused", refused ~= true, "ret=" .. tostring(refused))
                check("D: no client errors during the journeys", #seen.err == 0, vim.inspect(seen.err))
                vt.teardown()
                check("teardown removes :VoiceTyping", vim.api.nvim_get_commands({}).VoiceTyping == nil)
                return finish()
              end, function()
                check("C: InsertLeave revokes the session (target lost, reported)", false, "loss=" .. vim.inspect(seen.loss) .. " ended=" .. vim.inspect(seen.ended) .. " err=" .. vim.inspect(seen.err) .. " phase=" .. phase(actions) .. " mode=" .. mode() .. " pinned=" .. tostring(actions.state().pinned) .. " state=" .. vim.inspect(actions.state()))
                return finish()
              end)
            end, function()
              check("C: session listening", false, "phase=" .. phase(actions))
              return finish()
            end)
          end)
        end)
      end, function()
        check("B: cancel ends the session promptly", false, "phase=" .. phase(actions))
        finish()
      end)
    end, function()
      check("B: session listening", false, "phase=" .. phase(actions))
      finish()
    end)
  end)
end
local okrun, err = xpcall(function()
  later(900, journeyA)
end, function(e)
  return debug.traceback(tostring(e), 2)
end)
if not okrun then
  check("driver", false, tostring(err))
  finish()
end

__VT_HELPER_EOF__
cat > "$WORK/nvim_pty_driver.py" <<'__VT_HELPER_EOF__'
#!/usr/bin/env python3
"""VALIDATION SCRATCH (deleted with /tmp/vt-val.*): PTY driver for the REAL-Neovim journey.
Recipe of integrations/neovim/tests/pty_undo_probe.py: nvim on a fresh PTY (a REAL Insert
session), the driver Lua loaded with -c luafile + startinsert; answers nvim's DA/CPR queries;
performs the Undo proof with REAL keystrokes (ESC, u) on marker files. Bounded (deadline +
killpg). Exit 0 all checks passed, 1 otherwise, 2 driver failure."""
import json, os, pty, signal, sys, time

rt, fifo, lua = sys.argv[1], sys.argv[2], sys.argv[3]
buf = os.path.join(rt, "nvbuf.txt")
open(buf, "w").close()
for n in ("nvres.json", "nvdone", "want-undo", "undo1", "want-undo2", "undo2"):
    try:
        os.remove(os.path.join(rt, n))
    except OSError:
        pass
pid, fd = pty.fork()
if pid == 0:  # child: session leader on the PTY (mirrors the repo probe)
    os.environ.update({"VT_FIFO": fifo, "VT_RT": rt, "TERM": "xterm-256color"})
    os.chdir(rt)
    os.execvp(
        "nvim",
        ["nvim", "-u", "NONE", "-i", "NONE", "-n", "-c", f"luafile {lua}", "-c", "startinsert", buf],
    )


def drain(t):
    end = time.monotonic() + t
    while time.monotonic() < end:
        try:
            import select

            r, _, _ = select.select([fd], [], [], 0.05)
            if not r:
                continue
            chunk = os.read(fd, 65536)
        except OSError:
            return False
        if b"\x1b[c" in chunk:
            os.write(fd, b"\x1b[?1;2c")
        if b"\x1b[6n" in chunk:
            os.write(fd, b"\x1b[1;1R")
    return True


def wait_marker(name, timeout):
    end = time.monotonic() + timeout
    p = os.path.join(rt, name)
    while time.monotonic() < end and not os.path.exists(os.path.join(rt, "nvdone")):
        if os.path.exists(p):
            return True
        drain(0.1)
    return os.path.exists(p)


def touch(name):
    open(os.path.join(rt, name), "w").write("1\n")


rc = 1
try:
    drain(1.0)  # startup + Insert entry
    if wait_marker("want-undo", 70):
        drain(0.4)
        os.write(fd, b"\x1b")  # leave Insert like a user
        drain(0.5)
        os.write(fd, b"u")  # ONE real Undo
        drain(0.6)
        touch("undo1")
        if wait_marker("want-undo2", 20):
            drain(0.3)
            os.write(fd, b"u")  # a second real Undo
            drain(0.6)
            touch("undo2")
            if wait_marker("want-esc", 40):  # journey C: a REAL Escape leaves Insert
                drain(0.3)
                os.write(fd, b"\x1b")
                drain(0.8)
    res = None
    end = time.monotonic() + 40
    while time.monotonic() < end:
        try:
            res = json.load(open(os.path.join(rt, "nvres.json")))
            break
        except (OSError, ValueError):
            drain(0.2)
    if res is None:
        print("E2E FAIL nvim driver produced no results (hung or crashed)")
        rc = 2
    else:
        for l in res["lines"]:
            print("E2E " + l[:240])
        print(f"E2E SUMMARY nvim pass={res['pass']} fail={res['fail']}")
        rc = 0 if res["fail"] == 0 and res["pass"] >= 20 else 1
finally:
    try:
        os.killpg(pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        os.waitpid(pid, 0)
    except OSError:
        pass
    os.close(fd)
sys.exit(rc)

__VT_HELPER_EOF__
cat > "$WORK/owner_probe.py" <<'__VT_HELPER_EOF__'
#!/usr/bin/env python3
"""owner_probe.py <rt_dir> <fifo> <voicectl> — a RAW owner client (the PRD's "client acting like
the adapters") against the REAL hermetic daemon: the documented recovery journey (voicectl
recover <id>), graceful Stop vs Cancel, the BUG-006 route lock, a second owner, lease expiry,
and the MIC-RELEASE regression checks (every end path must release the microphone).
Prints "E2E PASS|FAIL <name> <detail>" and "E2E SUMMARY owner pass=N fail=M"."""
import json, os, socket, subprocess, sys, time, uuid

rt, fifo, voicectl = sys.argv[1], sys.argv[2], sys.argv[3]
PATH = os.path.join(rt, "voice-typing", "control.sock")
res = {"pass": 0, "fail": 0}


def check(name, cond, detail=""):
    res["pass" if cond else "fail"] += 1
    print(f"E2E {'PASS' if cond else 'FAIL'} {name} {str(detail)[:230]}", flush=True)


def tell(cmd):
    with open(fifo, "w") as f:
        f.write(cmd + "\n")
    for _ in range(400):  # wait for the launcher's ack (bounded)
        p = os.path.join(rt, "ack")
        if os.path.exists(p):
            a = open(p).read().strip()
            os.remove(p)
            return a
        time.sleep(0.02)
    return "<no ack>"


class Client:
    def __init__(self):
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.s.settimeout(12.0)
        self.s.connect(PATH)
        self.buf = b""

    def send(self, obj):
        self.s.sendall((json.dumps(obj) + "\n").encode())

    def recv(self, timeout=12.0):
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buf:
            left = deadline - time.monotonic()
            if left <= 0:
                raise socket.timeout
            self.s.settimeout(left)
            chunk = self.s.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def expect(self, timeout=12.0, sid=None):
        """Next non-pong frame; pings while stalled iff sid is given (a live adapter does)."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                obj = self.recv(timeout=min(0.5, max(0.05, deadline - time.monotonic())))
            except socket.timeout:
                if time.monotonic() >= deadline:
                    return None
                if sid:
                    self.send({"cmd": "ping", "id": sid})
                continue
            if obj is None or obj.get("event") != "pong":
                return obj

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


def owner():
    c = Client()
    sid = str(uuid.uuid4())
    c.send({"cmd": "editor-start", "version": 1, "id": sid, "context": ""})
    f1 = c.recv()
    f2 = c.expect(sid=sid) if f1 and f1.get("event") == "starting" else None
    return c, sid, f1, f2


def ctl(*args):
    env = dict(os.environ, XDG_RUNTIME_DIR=rt)
    p = subprocess.run([voicectl, *args], capture_output=True, text=True, timeout=30, env=env)
    lines = [l for l in p.stdout.strip().splitlines() if l.startswith(("listening", "native", "error"))]
    return p.returncode, " | ".join(x[:64] for x in lines), p.stderr.strip()[:120]


def recover(*args):
    env = dict(os.environ, XDG_RUNTIME_DIR=rt)
    p = subprocess.run([voicectl, "recover", *args], capture_output=True, text=True, timeout=30, env=env)
    return p.returncode, p.stdout, p.stderr


def mic_released(name, timeout=6.0):
    """REGRESSION CHECK: the microphone must be released promptly after the session ended."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if "listening=False" in tell("blockers"):
            check(name, True, f"released {time.monotonic() - t0:.1f}s after the end")
            return True
        time.sleep(0.2)
    rc, out, err = ctl("status")
    check(name, False, f"STILL reserved {timeout:.0f}s after `ended`; `voicectl status` says: {out}")
    return False


def unblock():
    """The only user workaround for a leaked reservation: an explicit `voicectl stop`."""
    ctl("stop")
    tell("unflight")


# (1) ACK deadline: an offered final is never ACKed (frozen editor) ------------------------
c, sid, f1, f2 = owner()
check("1: owner reaches listening", f1 and f1.get("event") == "starting" and f2 and f2.get("event") == "listening", f"{f1} {f2}")
tell("say The quick brown fox.")
t0 = time.monotonic()
off = c.expect(sid=sid)
check("1: the daemon offers the final", off and off.get("event") == "final" and off.get("seq") == 1, off)
end = c.expect(timeout=9)  # the client goes silent (no ACK, no ping) — a frozen editor
dt = time.monotonic() - t0
check("1: the unACKed offer ends the session at the 5 s ACK deadline, recoverable", end and end.get("event") == "ended" and end.get("reason") == "timeout" and end.get("recoverable") is True and 4.0 < dt < 8.0, f"{end} after {dt:.1f}s")
c.close()
rc, out, err = recover(sid)
check("1: `voicectl recover <id>` prints the unconfirmed text (exit 0)", rc == 0 and out.strip() == "The quick brown fox.", f"rc={rc} out={out!r} err={err.strip()[:90]}")
tell("dump")
base = json.load(open(os.path.join(rt, "dump.json")))
tell("say SPOKEN AFTER THE SESSION ENDED")
time.sleep(0.8)
tell("dump")
after = json.load(open(os.path.join(rt, "dump.json")))
typed_after = after["typed"][len(base["typed"]):]
check("1: MIC RELEASE after an ACK-timeout end — later speech must NOT take the system-wide typing route", mic_released("1: microphone released after `ended` (ACK timeout)", 6.0) and not typed_after, f"system-wide typed after the session ended: {typed_after}")
rc, out, err = ctl("toggle")
check("1: `voicectl toggle` is not silently refused", "listening: on" in out or err != "", f"stdout={out!r} stderr={err!r}")
# HARNESS STATE REPAIR (2026-11-28, during the VT-001 fix): restore the daemon for the
# remaining journeys UNCONDITIONALLY. The old `if typed_after` gate assumed a non-empty
# typed_after (the leak symptom); in the FIXED state the speech after `ended` is dropped
# (typed_after empty — the fix working as intended) and the toggle above legitimately ARMS
# a fresh generic session (`listening: on`, which check 1 expects). Left armed, that
# session busy-refuses every later editor-start — a script state bug, not a product one.
unblock()

# (2) Cancel with an unACKed offer: nothing applied, recoverable, no 5 s wait -----------------
c, sid, f1, f2 = owner()
check("2: owner reaches listening", f1 and f1.get("event") == "starting" and f2 and f2.get("event") == "listening", f"{f1} {f2}")
t0 = time.monotonic()
tell("say Cancel me please.")
off = c.expect(sid=sid)
c.send({"cmd": "cancel", "id": sid})
end = c.expect(sid=sid)
dt = time.monotonic() - t0
check("2: cancel ends promptly and applies nothing", end and end.get("event") == "ended" and end.get("reason") == "cancelled" and dt < 3.0, f"{end} after {dt:.1f}s")
c.close()
rc, out, err = recover(sid)
check("2: the unconfirmed words stay recoverable after cancel", rc == 0 and out.strip() == "Cancel me please.", f"rc={rc} out={out!r}")
mic_released("2: microphone released after cancel", 4.0)

# (3) graceful Stop with an utterance in flight: finishing -> ONE drain offer -> applied -> stopped
c, sid, f1, f2 = owner()
check("3: owner reaches listening", f1 and f1.get("event") == "starting" and f2 and f2.get("event") == "listening", f"{f1} {f2}")
tell("inflight")
c.send({"cmd": "stop", "id": sid})
f = c.expect(sid=sid)
check("3: stop is acknowledged by `finishing` first", f and f.get("event") == "finishing", f)
tell("say and this is the last sentence")
off = c.expect(sid=sid)
check("3: the daemon offers the drained utterance", off and off.get("event") == "final" and off.get("seq") == 1 and off.get("text", "").startswith("and this"), off)
t0 = time.monotonic()
if off:
    c.send({"cmd": "applied", "id": sid, "seq": off["seq"]})
end = c.expect(sid=sid)
dt = time.monotonic() - t0
check("3: a verified ACK ends the session normally and PROMPTLY", end and end.get("event") == "ended" and end.get("reason") == "stopped" and end.get("recoverable") is False and dt < 2.0, f"{end} after {dt:.1f}s")
c.close()
rc, out, err = recover(sid)
check("3: nothing left to recover after a clean Stop", rc != 0, f"rc={rc}")
tell("unflight")  # production run() clears the in-flight flag when text() returns
mic_released("3: microphone released after a clean Stop", 4.0)

# (4) BUG-006: a generic connection can NEVER become the owner mid-connection ----------------
g = Client()
g.send({"cmd": "status"})
r = g.recv()
check("4: generic status replies ok", r and r.get("ok") is True, str(r)[:100])
g.send({"cmd": "editor-start", "version": 1, "id": str(uuid.uuid4()), "context": ""})
r = g.recv()
check("4: a later editor-start on a generic connection is refused (BUG-006)", r is not None and r.get("ok") is False, str(r)[:140])
g.send({"cmd": "status"})
r = g.recv()
check("4: the generic connection keeps serving afterwards", r and r.get("ok") is True, str(r)[:80])
g.close()

# (5) two owners: the second is refused while the mic is reserved; the first is unaffected ----
c, sid, f1, f2 = owner()
c2, sid2, h1, h2 = owner()
check("5: a second owner is refused while the mic is reserved", h1 is not None and h1.get("event") != "starting", f"{h1}")
c2.close()
c.send({"cmd": "cancel", "id": sid})
end = c.expect(sid=sid)
check("5: the first owner's session is unaffected and ends on cancel", end and end.get("reason") == "cancelled", end)
c.close()

# (6) lease expiry: a silent owner is revoked by the daemon (EOF is the documented transport) --
c, sid, f1, f2 = owner()
t0 = time.monotonic()
end = c.expect(timeout=14)  # no pings at all
dt = time.monotonic() - t0
eof = False
try:
    eof = c.s.recv(1) == b""
except OSError:
    eof = True
check("6: a silent owner loses its lease within the window and sees EOF", eof and dt < 12, f"last frame {end} after {dt:.1f}s")
c.close()
mic_released("6: microphone released after lease expiry", 4.0)

# (7) REGRESSION: a malformed owner frame (protocol breach) must release the mic too ----------
c, sid, f1, f2 = owner()
if not (f1 and f1.get("event") == "starting"):
    check("7: an owner can start (no leaked reservation from an earlier journey)", False, str(f1))
    unblock()
    c, sid, f1, f2 = owner()
c.s.sendall(b'{"cmd": "ack", "id": "x", "seq": 1}\n')
end = c.expect(timeout=6)
c.close()
time.sleep(0.3)
rc, out, err = ctl("status")
ended = (end and end.get("reason") == "delivery_failed") or "native: ended" in out
check("7: a protocol breach ends the session as delivery_failed", ended, f"frame={end} status={out[:120]}")
if not mic_released("7: microphone released after a protocol-breach end", 6.0):
    unblock()
print(f"E2E SUMMARY owner pass={res['pass']} fail={res['fail']}")
sys.exit(0 if res["fail"] == 0 else 1)

__VT_HELPER_EOF__
cat > "$WORK/clipdrv.py" <<'__VT_HELPER_EOF__'
#!/usr/bin/env python3
"""Runs the REAL `voicectl session --copy` code path with ONLY the clipboard tools redirected
(ctl resolves a pinned absolute path first, so a PATH shim would NOT intercept). Never touches
the operator's clipboard. Usage: clipdrv.py <wl-copy> <wl-paste> <voicectl args...>"""
import sys

import voice_typing.ctl as c

c._WL_COPY, c._WL_PASTE = sys.argv[1], sys.argv[2]
sys.argv = [sys.argv[0]] + sys.argv[3:]
sys.exit(c.main())

__VT_HELPER_EOF__
cat > "$WORK/prop_streaming.py" <<'__VT_HELPER_EOF__'
#!/usr/bin/env python3
"""Independent randomized oracle for StreamingOutput (BUG-003): random utterances (sentence
punctuation, random capitalization), random partial wobble (truncated prefixes + stray words),
revision debounce off vs never. Asserts the final SCREEN equals the guard-adjusted transcript
and no rewind ever exceeds what the engine typed. Exit 1 on any real mismatch."""
import random, sys  # noqa: E401

sys.path.insert(0, "tests")
from test_streaming_commit import _make_stream  # noqa: E402  (repo doubles: recording backend)
from voice_typing.textproc import apply_streaming_guards  # noqa: E402

rng = random.Random(20261128)
VOCAB = "the quick brown fox jumps over the lazy dog today I need to buy some groceries let us meet at the cafe May Bob".split()


def screen_of(be):
    s = ""
    for kind, arg in be.calls:
        if kind == "type":
            s += arg
        else:
            n = min(arg, len(s))
            s = s[:-n] if n else s
    return s


trials = 1500
lazy = real = over = 0
examples = []
for t in range(trials):
    so, be, fb = _make_stream(revision_debounce_s=rng.choice([0.0, 10.0]))
    oracle = ""
    committed_before = ""
    for u in range(rng.randint(1, 7)):
        words = [rng.choice(VOCAB) for _ in range(rng.randint(1, 14))] + [f"u{t}x{u}"]
        if rng.random() < 0.3:
            words[0] = words[0].capitalize()
        final = " ".join(words) + rng.choice([".", "", ".", "", "!", "?"])
        for _ in range(rng.randint(0, 5)):
            k = rng.randint(1, max(1, len(final) - 1))
            p = final[:k]
            if rng.random() < 0.35:
                p = p + " " + rng.choice(VOCAB)
            so.on_partial(p)
        so.commit(final)
        target = apply_streaming_guards(committed_before, final)
        oracle += target + " "
        committed_before = oracle.rstrip()
    typed = sum(len(a) for k, a in be.calls if k == "type")
    bs = sum(a for k, a in be.calls if k == "bs")
    over += bs > typed
    scr = screen_of(be)
    if scr != oracle:
        if scr == oracle.rstrip() and so._committed == oracle:
            lazy += 1  # the documented browser-safe LAZY trailing separator
        else:
            real += 1
            if len(examples) < 3:
                examples.append((scr[-60:], oracle[-60:]))
print(f"E2E {'PASS' if real == 0 and over == 0 else 'FAIL'} streaming property oracle: {trials} randomized trials, real mismatches={real}, over-rewinds={over}, lazy-trailing-space-only={lazy}")
for s, o in examples:
    print(f"E2E NOTE   screen={s!r} oracle={o!r}")
sys.exit(0 if real == 0 and over == 0 else 1)

__VT_HELPER_EOF__
cat > "$WORK/cfg_fuzz.py" <<'__VT_HELPER_EOF__'
#!/usr/bin/env python3
"""Config-loader fuzz: every config key x 24 wrong-typed / out-of-range values. A load must
either raise TypeError/ValueError NAMING the key, or (documented exceptions) defer. Exit 1 on a
silent wrong-type acceptance that is not documented, or an error that does not name the key."""
import collections, dataclasses, json, os, sys, tempfile, tomllib  # noqa: E401

import voice_typing.config as C  # noqa: E402

DOCUMENTED_DEFERRED = {"feedback.state_file"}  # README/config.py: fails at file-open with a clear error


def lit(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(lit(x) for x in v) + "]"
    return repr(v)


keys = [(s.name, f.name, type(getattr(getattr(C.VoiceTypingConfig(), s.name), f.name)).__name__)
        for s in dataclasses.fields(C.VoiceTypingConfig) for f in dataclasses.fields(getattr(C.VoiceTypingConfig(), s.name))]
CANDS = ['"false"', '"true"', '"5"', '5', '5.0', '-1', '0', '101', '1e400', 'nan', 'inf', 'true', 'false', '[]', '[1]', '{}', '{a=1}', '""', '"cud"', '"chars"', '"gpu"', '"bogus"', '"\\u0000"', '[1, 2]']
base = tomllib.load(open("config.toml", "rb"))
d = tempfile.mkdtemp(prefix="vt-cfg-", dir=os.environ["VT_WORK"])
p = os.path.join(d, "c.toml")
accepted = collections.defaultdict(set)
unnamed = {}
ok = 0
for sec, key, typ in keys:
    for cand in CANDS:
        if cand in ("true", "false") and typ == "bool":
            continue
        with open(p, "w") as f:
            for s2, v2 in base.items():
                f.write(f"[{s2}]\n")
                for k2, val in v2.items():
                    f.write(f"{k2} = {cand if (s2, k2) == (sec, key) else lit(val)}\n")
        try:
            cfg = C.VoiceTypingConfig.from_toml_file(p)
            got = getattr(getattr(cfg, sec), key)
        except (TypeError, ValueError) as e:
            ok += 1
            if key not in str(e):
                unnamed[f"{sec}.{key}"] = cand + " -> " + str(e)[:50]
            continue  # a named rejection is the correct outcome; never reuse a stale `got`
        except Exception as e:  # any other exception type is a loader defect
            unnamed[f"{sec}.{key}"] = cand + " -> " + type(e).__name__ + ": " + str(e)[:50]
            continue
        gt = type(got).__name__
        fine = gt == typ or (typ == "float" and gt == "int") or (typ == "list" and isinstance(got, list) and all(isinstance(x, str) for x in got))
        if not fine:
            accepted[f"{sec}.{key}"].add(cand if gt != "list" else cand + "(list)")
bad = {k: v for k, v in accepted.items() if k not in DOCUMENTED_DEFERRED}
cases = len(keys) * len(CANDS)
print(f"E2E {'PASS' if not bad and not unnamed else 'NOTE  '} config fuzz: {len(keys)} keys / {cases} cases, rejected naming the key={ok}, silently accepted with a wrong type={sum(len(v) for v in accepted.values())} (documented deferred: {sorted(k for k in accepted if k in DOCUMENTED_DEFERRED)})")
for k, v in bad.items():
    print(f"E2E FAIL config fuzz: `{k}` silently accepts a wrong type: {sorted(v)[:6]}")
for k, v in unnamed.items():
    print(f"E2E FAIL config fuzz: `{k}` error does not name the key: {v}")
sys.exit(0 if not bad and not unnamed else 1)

__VT_HELPER_EOF__

# fake clipboard tools (never the real ones): stdin -> file / file -> stdout
printf '#!/bin/sh\ncase "$0" in *wl-paste) exec cat "$VT_CLIPDIR/clip.bin";; esac\nhead -c 2000000 > "$VT_CLIPDIR/clip.bin"\n' > "$WORK/bin/fakeclip.sh"
chmod +x "$WORK/bin/fakeclip.sh"; ln -sf "$WORK/bin/fakeclip.sh" "$WORK/bin/wl-copy"; ln -sf "$WORK/bin/fakeclip.sh" "$WORK/bin/wl-paste"

# ---------------------------------------------------------------- phase 0: preflight
if want 0; then
  echo "-- phase 0: preflight"
  [ -x "$PY" ] && ok "venv python present" || ko "venv python missing"
  for t in node npm nvim jq; do command -v "$t" >/dev/null 2>&1 && ok "tool on PATH: $t ($(command -v "$t"))" || ko "tool missing: $t"; done
  timeout 20 "$PY" -c 'import sys; assert sys.version_info[:2]==(3,12)' 2>/dev/null && ok "python 3.12" || ko "python != 3.12"
  dirty=$(git -C "$ROOT" status --porcelain 2>/dev/null | grep -vE 'validate\.sh|validation_report\.md|validation_result\.json' | head -3 | tr '\n' ';')
  [ -z "$dirty" ] && ok "checkout clean (apart from the validation's own output files)" || note "checkout has local changes: $dirty"
fi

# ---------------------------------------------------------------- phase 1: lint (no gate in this repo)
if want 1; then
  echo "-- phase 1: lint (informational — README: 'there is no ruff/mypy gate; pytest is the gate')"
  if command -v ruff >/dev/null 2>&1; then
    out=$(cd "$ROOT" && timeout 120 ruff check voice_typing tests --output-format concise 2>&1 | grep -E '^Found [0-9]+ error|All checks passed' | tail -1)
    case "$out" in *"All checks passed"*) ok "ruff check voice_typing tests: clean";; *) note "ruff (informational — NOT a repo gate): $out (default rule set E/F)";; esac
  else note "ruff not installed; skipped"; fi
fi

# ---------------------------------------------------------------- phase 2: typecheck
if want 2; then
  echo "-- phase 2: typecheck"
  out=$(cd "$ROOT/integrations/pi" && timeout 300 npm run typecheck 2>&1); rc=$?
  [ $rc -eq 0 ] && ok "integrations/pi: npm run typecheck (tsc --noEmit)" || { ko "integrations/pi: npm run typecheck rc=$rc"; printf '%s\n' "$out" | tail -15 | sed 's/^/      /'; }
fi

# ---------------------------------------------------------------- phase 3: style
if want 3; then
  echo "-- phase 3: style"
  if ls "$ROOT"/.editorconfig "$ROOT"/.prettierrc* "$ROOT"/ruff.toml "$ROOT"/.prettierrc* >/dev/null 2>&1 || ls "$ROOT"/integrations/pi/.prettierrc* >/dev/null 2>&1; then
    note "formatter config present but no formatter script is wired; skipped"
  else note "no formatter/style config in the repo (no .editorconfig/.prettierrc/ruff.toml; pyproject has no black/ruff-format) — nothing to run"; fi
fi

# ---------------------------------------------------------------- phase 4: unit tests
if want 4; then
  echo "-- phase 4: unit tests (pytest per file under timeout, node --test, Neovim Lua gate)"
  GPU_FILES=' tests/test_cuda_check.py tests/test_feed_audio.py tests/test_streaming.py '
  BASE="$(grep -oE 'tests/test_daemon\.py::[A-Za-z0-9_]+' "$ROOT/tests/G1_BASELINE.md" | sort -u)"
  tp=0; tf=0; files=0
  for f in "$ROOT"/tests/test_*.py; do
    rel="${f#"$ROOT"/}"
    case "$GPU_FILES" in *" $rel "*) continue;; esac
    [ "$(stat -c%s "$WORK/pytest-detail.log" 2>/dev/null || echo 0)" -gt 400000 ] && { note "pytest detail log cap reached"; break; }
    files=$((files + 1))
    out=$(cd "$ROOT" && timeout 420 "$PY" -m pytest "$rel" -q --tb=line -p no:cacheprovider 2>&1); rc=$?
    summ=$(printf '%s\n' "$out" | grep -E '[0-9]+ (passed|failed|error)' | tail -1 | tr -d '=' | sed 's/  */ /g' | cut -c1-80)
    p=$(printf '%s' "$summ" | grep -oE '[0-9]+ passed' | grep -oE '[0-9]+'); tp=$((tp + ${p:-0}))
    names=$(printf '%s\n' "$out" | grep -oE '^FAILED [^ ]+' | sed 's/^FAILED //' | sort)
    if [ "$rc" -eq 124 ]; then ko "pytest $rel: TIMED OUT (420 s) — a hang vector"; continue; fi
    if [ "$rc" -eq 0 ]; then ok "pytest $rel: $summ"; else
      tf=$((tf + $(printf '%s\n' "$names" | grep -c .)))
      if [ "$rel" = "tests/test_daemon.py" ]; then
        newn=$(comm -23 <(printf '%s\n' "$names") <(printf '%s\n' "$BASE") | grep . || true)
        knownn=$(comm -12 <(printf '%s\n' "$names") <(printf '%s\n' "$BASE") | grep -c . || true)
        [ -n "$newn" ] && ko "pytest $rel: NEW failures vs the G1 baseline: $(printf '%s' "$newn" | tr '\n' ' ')" || note "pytest $rel: $knownn known G1-baseline failures only"
      else ko "pytest $rel rc=$rc: $summ :: $(printf '%s' "$names" | tr '\n' ' ' | cut -c1-200)"; fi
      printf '%s\n' "$out" | grep -E '^(FAILED|ERROR)|Error' | head -12 >> "$WORK/pytest-detail.log"
    fi
  done
  [ "$tf" -eq 0 ] && ok "pytest CPU sweep: $files files, $tp passed, 0 failed" || note "pytest CPU sweep: $files files, $tp passed, $tf failed (details above)"
  dm=$(cd "$ROOT" && timeout 500 "$PY" -m pytest tests/test_daemon.py -q --tb=no -p no:cacheprovider 2>&1 | tail -1 | tr -d '=')
  case "$dm" in *"failed"*|*"error"*) : ;; *) grep -q '20 legacy' "$ROOT/README.md" && grep -qiE '20 (legacy|case)' "$ROOT/AGENTS.md" && ko "stale docs: README.md/AGENTS.md/tests/G1_BASELINE.md still describe '20 legacy reds' in tests/test_daemon.py, but the file is green ($dm)";; esac
  out=$(cd "$ROOT/integrations/pi" && timeout 400 npm test 2>&1); rc=$?
  np=$(printf '%s\n' "$out" | grep -E '^ℹ pass ' | grep -oE '[0-9]+'); nf=$(printf '%s\n' "$out" | grep -E '^ℹ fail ' | grep -oE '[0-9]+')
  [ "$rc" -eq 0 ] && [ "${nf:-1}" -eq 0 ] && ok "integrations/pi: node --test (${np} pass, $(printf '%s\n' "$out" | grep -E '^ℹ skipped ' | grep -oE '[0-9]+') skipped)" || { ko "integrations/pi: node --test rc=$rc fail=${nf:-?}"; printf '%s\n' "$out" | grep -E '^[✖]|not ok' | head -10 | sed 's/^/      /'; }
  out=$(timeout 480 sh "$ROOT/integrations/neovim/tests/run.sh" 2>&1); rc=$?
  [ "$rc" -eq 0 ] && ok "integrations/neovim: tests/run.sh (syntax, vectors, client, splice+PTY undo, UI, actions, setup, real pipe) — $(printf '%s\n' "$out" | grep -cE 'ALL GREEN|PIPE OK') suites green" || { ko "integrations/neovim: tests/run.sh rc=$rc"; printf '%s\n' "$out" | grep -iE 'fail|error' | head -8 | sed 's/^/      /'; }
  printf '%s\n' "$out" | grep -q 'E174' && note "Neovim gate (VT-005): run.sh printed an editor error from an INTENTIONAL failure path ('E174: Command already exists') next to ALL GREEN — error text inside a green gate"
  [ -e "$ROOT/integrations/neovim/tests/.pipe_test.sock" ] && ko "run.sh left its test socket behind in the checkout" || ok "run.sh left no socket in the checkout"
fi

# ---------------------------------------------------------------- phase 5: E2E
if want 5; then
  echo "-- phase 5: E2E (private daemon + real voicectl / raw owner / real Neovim / oracle / fuzz / GPU)"

  # 5.1 the README 'First run' journey, block mode, real CLI processes
  if start_daemon cli 0; then
    st=$(ctl status); up=$(printf '%s\n' "$st" | awk '/^uptime:/{print $2}' | tr -d 's')
    case "$st" in *"listening: off"*) ok "5.1 isolation: 'voicectl status' answers from the PRIVATE daemon (uptime ${up}s, never the live service) — listening: off";; *) ko "5.1 private daemon status unexpected: $(printf '%s' "$st" | head -2 | tr '\n' ';')";; esac
    r=$(ctl toggle); w=""; for i in $(seq 1 50); do w=$(ctl status | head -1); [ "$w" = "listening: on" ] && break; sleep 0.1; done
    [ "$r" = "listening: on" ] && [ "$w" = "listening: on" ] && ok "5.1 'voicectl toggle' arms (listening: on)" || ko "5.1 toggle: reply '$r' status '$w'"
    a=$(say "say Hello from the fake recorder.")
    say dump >/dev/null; scr=$(typed_screen)
    [ "$scr" = "Hello from the fake recorder. " ] && ok "5.1 a final is delivered (block mode: final + trailing space)" || ko "5.1 delivered '$scr' (ack $a)"
    r=$(ctl toggle); w=""; for i in $(seq 1 50); do w=$(ctl status | head -1); [ "$w" = "listening: off" ] && break; sleep 0.1; done
    [ "$r" = "listening: off" ] && [ "$w" = "listening: off" ] && ok "5.1 'voicectl toggle' disarms (listening: off)" || ko "5.1 toggle off: reply '$r' status '$w'"
    s=$(ctl session); [ "$s" = "Hello from the fake recorder." ] && ok "5.1 'voicectl session' prints the completed session" || ko "5.1 session: '$s'"
    say "seed 12000" >/dev/null; s=$(ctl session); n=$(printf '%s' "$s" | wc -c)
    [ "$n" -gt 100000 ] && case "$s" in "word0 word1 word2"*"word11999") ok "5.1 BUG-001: 'voicectl session' returns a >32 KiB session whole ($n bytes)";; *) ko "5.1 large session malformed";; esac || ko "5.1 large session truncated/empty ($n bytes): $(printf '%s' "$s" | head -c 80)"
    r=$(VT_CLIPDIR="$WORK" timeout 30 "$PY" "$WORK/clipdrv.py" "$WORK/bin/wl-copy" "$WORK/bin/wl-paste" session --copy 2>&1)
    cmp -s "$WORK/clip.bin" <(printf '%s' "$s") && case "$r" in "copied "*" chars") ok "5.1 'session --copy' stages the exact bytes (no newline) via the real copy path with redirected clipboard tools";; *) ko "5.1 session --copy: $r";; esac || ko "5.1 clipboard bytes differ from the session text (${r})"
    r=$(timeout 15 "$PY" -c 'import json,os,socket,sys
p=os.path.join(os.environ["XDG_RUNTIME_DIR"],"voice-typing","control.sock"); s=socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(p)
import json
for line in (b"{\"cmd\":\"bogus\"}\n", b"\n", b"{\"cmd\":\"status\"}\n"):
    s.sendall(line); print("ok=" + str(json.loads(s.recv(65536).decode().splitlines()[0])["ok"]))' 2>&1)
    [ "$r" = "ok=False
ok=False
ok=True" ] && ok "5.1 generic lockstep: unknown command and blank line each get ONE error reply; the connection keeps serving" || ko "5.1 generic lockstep replies: $r"
    r=$(ctl recover 2>&1 | head -c 60); case "$r" in *"nothing to recover"*) ok "5.1 'voicectl recover' with no native history: clear message";; *) ko "5.1 recover: $r";; esac
    q=$(ctl quit); stop_daemon
    r=$(ctl status); [ -n "$(printf '%s' "$r" | head -1)" ] && { case "$r" in *"listening:"*) ko "5.1 daemon still answering after quit + exit";; *) ok "5.1 after 'voicectl quit' and exit the socket is down: $(printf '%s' "$r" | head -1 | cut -c1-70)";; esac; }
  fi

  # 5.2 streaming mode: the BUG-003 transcript shape through the real daemon
  if start_daemon str 1; then
    ctl start-stream >/dev/null; for i in $(seq 1 50); do [ "$(ctl status | head -1)" = "listening: on" ] && break; sleep 0.1; done
    say "partial Hello there" >/dev/null;   say "say Hello there." >/dev/null
    say "partial Second one" >/dev/null;    say "say Second one." >/dev/null
    say "say no period here" >/dev/null;    say "say Next sentence." >/dev/null
    say "partial Third utt" >/dev/null;     say "say Third utt, revised." >/dev/null
    say dump >/dev/null; scr=$(typed_screen); ctl stop >/dev/null
    [ "$scr" = "Hello there. Second one. no period here next sentence third utt, revised " ] && ok "5.2 BUG-003 (real daemon, streaming): sentence periods survive and the mid-paragraph guard lowercases only after a period-less final" || ko "5.2 streaming transcript: '$scr'"
    stop_daemon
  fi

  # 5.3 raw owner: recovery journey, Stop vs Cancel, route lock, second owner, lease, MIC RELEASE
  if start_daemon own 0; then
    VT_WORK="$WORK" probe "5.3 owner/recovery" "$PY" "$WORK/owner_probe.py" "$RT" "$FIFO" "$ROOT/.venv/bin/voicectl"
    stop_daemon
  fi

  # 5.4 REAL Neovim (PTY, real Insert session) + REAL plugin + REAL daemon
  if start_daemon nv 0 && command -v nvim >/dev/null 2>&1; then
    VT_FIFO="$FIFO" VT_RT="$RT" probe "5.4 neovim" "$PY" "$WORK/nvim_pty_driver.py" "$RT" "$FIFO" "$WORK/e2e_nvim_pty.lua"
    stop_daemon
  else stop_daemon; fi

  # 5.5 streaming property oracle  5.6 config fuzz  5.7 docs parity
  probe_in() { local dir="$1" old="$PWD"; shift; cd "$dir"; probe "$@"; cd "$old"; }  # NO subshell: counters must survive
  probe_in "$ROOT" "5.5 streaming-oracle" "$PY" "$WORK/prop_streaming.py"
  probe_in "$ROOT" "5.6 config-fuzz" "$PY" "$WORK/cfg_fuzz.py"
  r=$(cd "$ROOT" && timeout 60 "$PY" -c 'import dataclasses;from pathlib import Path;from voice_typing import config as C
c=C.VoiceTypingConfig(); ks=[f"{s.name}.{f.name}" for s in dataclasses.fields(c) for f in dataclasses.fields(getattr(c,s.name))]; t=Path("README.md").read_text()
m=[k for k in ks if f"`{k}`" not in t]; print(len(ks), len(m), m)' 2>&1)
  set -- $r; [ "$1" = "28" ] && [ "$2" = "0" ] && ok "5.7 BUG-010: all $1 config keys are documented in the README table" || ko "5.7 config keys missing from README: $r"

  # 5.8 real-GPU T8 harness on the repo's own WAV fixtures (skipped without a GPU)
  if [ "${VT_SKIP_GPU:-0}" = "1" ]; then note "5.8 GPU T8 harness skipped (VT_SKIP_GPU=1)"
  elif command -v nvidia-smi >/dev/null 2>&1 && ls "$ROOT"/tests/out/utt_*.wav >/dev/null 2>&1; then
    for f in tests/test_streaming.py tests/test_feed_audio.py tests/test_cuda_check.py; do
      out=$(cd "$ROOT" && timeout 900 "$PY" -m pytest "$f" -q --tb=short -p no:cacheprovider 2>&1); rc=$?
      summ=$(printf '%s\n' "$out" | grep -E '[0-9]+ (passed|failed|error|skipped)' | tail -1 | tr -d '=' | sed 's/  */ /g')
      [ "$rc" -eq 0 ] && ok "5.8 GPU $f: $summ" || { ko "5.8 GPU $f rc=$rc: $summ"; printf '%s\n' "$out" | grep -E '^(FAILED|ERROR)|Error|assert' | head -6 | sed 's/^/      /'; }
    done
  else note "5.8 GPU T8 harness skipped (no nvidia-smi or no tests/out/*.wav)"; fi
fi

echo
echo "== VALIDATION SUMMARY: PASS=$PASS FAIL=$FAIL =="
for i in "${FAILED[@]:-}"; do [ -n "$i" ] && echo "   - $i"; done
[ "$FAIL" -eq 0 ] && echo "RESULT: CLEAN" || echo "RESULT: ISSUES FOUND ($FAIL)"
exit $([ "$FAIL" -eq 0 ] && echo 0 || echo 1)

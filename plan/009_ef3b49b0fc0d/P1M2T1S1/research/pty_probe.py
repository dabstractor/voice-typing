#!/usr/bin/env python3
"""P1.M2.T1.S1 research probe (ran 2026-11-28, exit 0, no stray processes).

Starts the interactive TUI of each identified binary in an isolated PTY with a PRIVATE
HOME/XDG_* so no user config, API key, model, daemon or mic is touched; reads 14 s of
output; sends Ctrl+D twice; reports mouse/alt-screen mode marks and the visible tail.
Seed for tests/pi_adapter_smoke.py (stdlib only). Run under:  timeout 80 .venv/bin/python <this>
"""
import os, pty, time, select, shutil, fcntl, termios, struct, signal, re, tempfile


def strip(b):
    s = b.decode("utf-8", "replace")
    s = re.sub(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]", "", s)
    s = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", s)
    s = re.sub(r"\x1b[()][A-Za-z0-9]", "", s)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", s)


def probe(label, argv, seconds=14):
    T = tempfile.mkdtemp(prefix="p1m2t1s1-probe-")
    try:
        for d in ("home", "cfg", "run", "cache"):
            os.makedirs(os.path.join(T, d), mode=0o700)
        env = {"HOME": os.path.join(T, "home"), "XDG_CONFIG_HOME": os.path.join(T, "cfg"),
               "XDG_RUNTIME_DIR": os.path.join(T, "run"), "XDG_CACHE_HOME": os.path.join(T, "cache"),
               "TERM": "xterm-256color", "PATH": os.environ["PATH"], "LANG": "C.UTF-8"}
        t0 = time.monotonic()
        pid, fd = pty.fork()                      # child is a new session (setsid) -> killpg works
        if pid == 0:
            os.chdir(os.path.join(T, "home"))
            os.execvpe(argv[0], argv, env)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        buf = bytearray(); first = None
        while time.monotonic() - t0 < seconds:
            r, _, _ = select.select([fd], [], [], 0.5)
            if r:
                try:
                    d = os.read(fd, 65536)
                except OSError:
                    break
                if not d:
                    break
                if first is None:
                    first = round(time.monotonic() - t0, 2)
                buf += d
        os.write(fd, b"\x04"); time.sleep(0.4); os.write(fd, b"\x04")
        st = None
        for _ in range(20):
            p, s = os.waitpid(pid, os.WNOHANG)
            if p:
                st = s; break
            time.sleep(0.25)
        if st is None:
            try: os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError: pass
            os.waitpid(pid, 0)
        b = bytes(buf)
        marks = {k: (k.encode() in b) for k in ("[?1000h", "[?1002h", "[?1003h", "[?1006h",
                                                "[?1049h", "[>1u", "[?2004h", "[?25l")}
        print(f"--- {label}: bytes={len(b)} first_output_s={first} "
              f"exit={'sig' if st and st < 0 else st} mouse/alt marks={marks}")
        print(re.sub(r"\n{2,}", "\n", strip(b[-6000:]))[-900:].strip())
    finally:
        shutil.rmtree(T, ignore_errors=True)


if __name__ == "__main__":
    probe("upstream pi -ne", [shutil.which("pi"), "-ne"])
    probe("pi-bolt -ne", ["/home/dustin/.local/bin/pi-bolt", "-ne"])

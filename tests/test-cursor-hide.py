#!/usr/bin/env python3
"""Runs wiggle-monitor against a fake Hyprland socket and checks how it
answers HIDE for each way Hyprland can draw the cursor.

usage: test-cursor-hide.py PATH_TO_WIGGLE_MONITOR
"""

import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time

HIDE_APPLY_TIMEOUT_S = 0.6  # HIDE_APPLY_TIMEOUT_MS in wiggle-monitor.c


def monitors(tearing=(), scanout=()):
    return json.dumps([{
        "name": "TEST-1",
        "tearingBlockedBy": list(tearing),
        "directScanoutBlockedBy": list(scanout),
    }])


class FakeHyprland:
    """Answers Hyprland's command socket. `draw(seconds_since_hidden)`
    returns the monitors JSON, None before cursor:invisible is set."""

    def __init__(self, runtime, draw, eval_ok=True):
        self.draw = draw
        self.eval_ok = eval_ok
        self.hidden_at = None
        directory = os.path.join(runtime, "hypr", "test")
        os.makedirs(directory)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(os.path.join(directory, ".socket.sock"))
        self.server.listen(16)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                request = b""
                while chunk := conn.recv(4096):
                    request += chunk
                try:
                    conn.sendall(self.answer(request.decode()).encode())
                except BrokenPipeError:
                    pass

    def answer(self, request):
        if request.startswith("/eval"):
            if "invisible = true" in request and self.hidden_at is None:
                self.hidden_at = time.monotonic()
            return "ok" if self.eval_ok else "error: refused"
        if request == "j/monitors":
            since = None if self.hidden_at is None else time.monotonic() - self.hidden_at
            return self.draw(since)
        if request == "j/cursorpos":
            return '{"x": 100, "y": 100}'
        return "{}"

    def close(self):
        self.server.close()


def hide(helper, draw, eval_ok=True):
    """Sends HIDE and returns (answer, seconds it took)."""
    with tempfile.TemporaryDirectory() as runtime:
        fake = FakeHyprland(runtime, draw, eval_ok)
        env = dict(os.environ, XDG_RUNTIME_DIR=runtime, HYPRLAND_INSTANCE_SIGNATURE="test")
        # A device that doesn't exist: no real mouse is read.
        proc = subprocess.Popen([helper, "/nonexistent/wiggle-test-device"], env=env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1)
        try:
            time.sleep(0.1)
            start = time.monotonic()
            proc.stdin.write("HIDE\n")
            proc.stdin.flush()
            # POS lines (the pointer, tracked while hidden) come and go.
            while time.monotonic() - start < 3:
                ready, _, _ = select.select([proc.stdout], [], [], 3)
                if not ready:
                    break
                line = proc.stdout.readline().strip()
                if not line.startswith("POS "):
                    return line, time.monotonic() - start
            return None, time.monotonic() - start
        finally:
            proc.kill()
            proc.wait()
            fake.close()


def hardware_until(seconds):
    def draw(since):
        if since is not None and since >= seconds:
            # Hidden: cursor:invisible takes a software lock.
            return monitors(scanout=["SW"])
        return monitors(tearing=["HW_CURSOR"])
    return draw


failures = 0


def check(name, got, want, took, at_least=0.0, below=None):
    global failures
    ok = got == want and took >= at_least and (below is None or took < below)
    window = f">= {at_least:.2f}s" + (f" and < {below:.2f}s" if below else "")
    print(f"{'ok' if ok else 'FAIL'}: {name}: {got} after {took:.3f}s (want {want}, {window})")
    if not ok:
        failures += 1


def main():
    helper = sys.argv[1]
    t = HIDE_APPLY_TIMEOUT_S

    got, took = hide(helper, hardware_until(0.2))
    check("hardware cursor: HIDDEN once HW_CURSOR is gone", got, "HIDDEN", took, 0.15, t)

    got, took = hide(helper, lambda since: monitors(scanout=["SW"]))
    check("software cursor: HIDDEN only after the cursor tick", got, "HIDDEN", took, t - 0.05, t + 0.4)

    got, took = hide(helper, hardware_until(float("inf")))
    check("hardware cursor never hidden: HIDE_FAILED, not HIDDEN", got, "HIDE_FAILED", took, t - 0.05, t + 0.4)

    got, took = hide(helper, lambda since: "")
    check("no answer about monitors: HIDDEN only after the cursor tick", got, "HIDDEN", took, t - 0.05, t + 0.4)

    got, took = hide(helper, lambda since: monitors())
    check("no cursor flags: wait for the cursor tick", got, "HIDDEN", took, t - 0.05, t + 0.4)

    got, took = hide(helper, hardware_until(0), eval_ok=False)
    check("cursor:invisible refused: HIDE_FAILED at once", got, "HIDE_FAILED", took, 0, 0.15)

    got, took = hide(helper, lambda since: monitors(tearing=["HW_CURSOR"]) if since is None else "")
    check("failed hardware visibility query: HIDE_FAILED", got, "HIDE_FAILED", took, t - 0.05, t + 0.4)

    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()

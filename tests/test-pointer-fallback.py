"""Exercise the bundled helper with no input device and simulated Hyprland IPC."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time


with tempfile.TemporaryDirectory(prefix="wiggle-") as runtime, socket.socket(socket.AF_UNIX) as server:
    directory = Path(runtime) / "hypr" / "test"
    directory.mkdir(parents=True)
    server.bind(str(directory / ".socket.sock"))
    server.listen()
    server.settimeout(0.7)
    env = dict(os.environ, XDG_RUNTIME_DIR=runtime, HYPRLAND_INSTANCE_SIGNATURE="test")
    helper = subprocess.Popen(
        [sys.argv[1], str(Path(runtime) / "missing-device")],
        env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    samples = [(x, 400) for x in [500] * 5 + list(range(500, 721, 20)) + [720] * 70]
    samples += [(x, 420) for x in [620, 720] * 8]
    try:
        for x, y in samples:
            with server.accept()[0] as connection:
                request = connection.recv(256)
                assert request == b"j/cursorpos", request
                connection.sendall(json.dumps({"x": x, "y": y}).encode())
        # Give the helper time to consume the final reply before sending SIGTERM.
        time.sleep(0.01)
    finally:
        helper.terminate()
        try:
            output, _ = helper.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            helper.kill()
            helper.communicate()
            raise
    shakes = [line for line in output.splitlines() if line.startswith("SHAKE ")]
    assert shakes, output
    assert all(line in {"SHAKE 620 420", "SHAKE 720 420"} for line in shakes), output

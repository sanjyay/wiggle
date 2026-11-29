"""Exercise the bundled helper with no input device and simulated Hyprland IPC."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile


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
        points = iter(samples)
        while True:
            with server.accept()[0] as connection:
                request = connection.recv(256)
                if request == b"j/monitors":
                    connection.sendall(b'[{"directScanoutBlockedBy":["SW"]}]')
                elif request == b"j/activewindow":
                    connection.sendall(b'{}')
                else:
                    assert request == b"j/cursorpos", request
                    point = next(points, None)
                    if point is None:
                        break
                    x, y = point
                    connection.sendall(json.dumps({"x": x, "y": y}).encode())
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

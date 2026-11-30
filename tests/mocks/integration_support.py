"""Real-server test helpers. No production modules are replaced."""
import contextlib
from pathlib import Path
import select
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@contextlib.contextmanager
def real_server():
    binary = ROOT / "build/fsp_server"
    if not binary.is_file() or not (ROOT / "client/connection.py").is_file():
        raise unittest.SkipTest("Peer server/client modules are not integrated yet")
    from client.connection import FspConnection
    with tempfile.TemporaryDirectory() as directory:
        with subprocess.Popen([str(binary), "--host", "127.0.0.1", "--port", "0", "--data-dir", directory],
                              cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
            connections = []
            try:
                if not select.select([server.stdout], [], [], 10)[0]:
                    raise AssertionError("Server did not print READY")
                line = server.stdout.readline().strip()
                if not line.startswith("READY "):
                    raise AssertionError(f"Unexpected server startup: {line}")
                port = int(line.split()[1])

                def connect():
                    conn = FspConnection()
                    conn.connect("127.0.0.1", port)
                    connections.append(conn)
                    return conn

                yield connect
            finally:
                for conn in connections:
                    conn.close()
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


def register_login(conn, username):
    args = {"username": username, "password": "password123"}
    conn.request("REGISTER", args)
    return conn.request("LOGIN", args)

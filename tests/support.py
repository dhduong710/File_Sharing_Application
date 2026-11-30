"""Real local server fixture; READY synchronization and disposable data only."""
from pathlib import Path
import os
import select
import socket
import subprocess
import tempfile

from client.connection import FspConnection
from client import protocol

ROOT = Path(__file__).resolve().parents[1]


class RunningServer:
    def __init__(self, data_dir=None, env=None):
        self.temp = tempfile.TemporaryDirectory(prefix='fsp-m1-') if data_dir is None else None
        self.data_dir = Path(self.temp.name if self.temp else data_dir)
        self.process = None
        self.env = env
        self.port = None
        self.stderr = ''

    def start(self):
        self.process = subprocess.Popen([str(ROOT/'build/fsp_server'), '--port', '0',
                                        '--data-dir', str(self.data_dir)],
                                       cwd='/tmp', env={**os.environ, **(self.env or {})}, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if not select.select([self.process.stdout], [], [], 10)[0]:
            self.stop()
            raise AssertionError('Server failed to announce READY')
        line = self.process.stdout.readline().strip()
        if not line.startswith('READY '):
            self.stop()
            raise AssertionError(f'Startup failed: {line}: {self.stderr}')
        self.port = int(line.split()[1])
        return self

    def connection(self):
        conn = FspConnection()
        conn.connect('127.0.0.1', self.port)
        return conn

    def raw(self):
        conn = socket.create_connection(('127.0.0.1', self.port), timeout=3)
        conn.settimeout(3)
        return conn

    def stop(self):
        if self.process is None: return
        self.process.terminate()
        try:
            _, self.stderr = self.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill(); self.process.communicate()
            raise AssertionError('Server did not drain workers on shutdown')
        if self.process.returncode != 0 and self.port is not None:
            raise AssertionError(f'Server exited {self.process.returncode}: {self.stderr}')
        self.process = None

    def expect_crash(self, code=86):
        process = self.process
        _, self.stderr = process.communicate(timeout=10)
        self.process = None
        if process.returncode != code:
            raise AssertionError(f'Expected crash {code}, got {process.returncode}: {self.stderr}')

    def __enter__(self):
        try: return self.start()
        except Exception:
            if self.temp: self.temp.cleanup()
            raise

    def __exit__(self, *exc):
        try: self.stop()
        finally:
            if self.temp: self.temp.cleanup()


def receive(sock):
    def exact(n):
        data = bytearray()
        while len(data) < n:
            chunk = sock.recv(n-len(data))
            if not chunk: raise EOFError('Incomplete frame')
            data.extend(chunk)
        return bytes(data)
    header = exact(12)
    kind, length = protocol.decode_header(header)
    return protocol.Frame(kind, exact(length))


def request(sock, rid, op, args):
    sock.sendall(protocol.encode_frame(protocol.encode_control({'rid':rid, 'op':op, 'args':args})))
    return protocol.decode_control(receive(sock).payload)

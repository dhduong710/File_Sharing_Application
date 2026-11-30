"""Duc's real-server fixtures; production networking and transfer service."""
from pathlib import Path
import tempfile
import threading
import unittest

from client.errors import FspError
from client.transfer import TransferService
from support import RunningServer


class DucResourceCase(unittest.TestCase):
    def setUp(self):
        self.server = RunningServer().__enter__()
        self.addCleanup(self.server.__exit__, None, None, None)
        self.local = tempfile.TemporaryDirectory(prefix='fsp-duc-m2-')
        self.addCleanup(self.local.cleanup)
        self.root = Path(self.local.name)
        self.alice = self.account('alice')

    def account(self, name):
        conn = self.server.connection()
        self.addCleanup(conn.close)
        args = dict(username=name, password='duc-m2-test-password')
        conn.request('REGISTER', args)
        conn.request('LOGIN', args)
        return conn

    def upload(self, path, content=b'file contents\x00\xff'):
        source = self.root/'source'
        source.write_bytes(content)
        return TransferService(self.alice).upload(source, path, lambda *args: None, threading.Event())

    def error(self, conn, op, args, code):
        with self.assertRaises(FspError) as caught:
            conn.request(op, args)
        self.assertEqual(caught.exception.code, code)

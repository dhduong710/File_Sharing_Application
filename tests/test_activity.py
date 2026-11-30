import sqlite3
import unittest

from client.errors import FspError
from support import RunningServer


class ActivityTests(unittest.TestCase):
    def test_failed_credentials_are_redacted_and_unattributed(self):
        with RunningServer() as server:
            alice, other = server.connection(), server.connection()
            try:
                password = "test-password-123"
                wrong = "incorrect-test-password"
                args = {"username": "alice", "password": password}
                alice.request("REGISTER", args)
                alice.request("LOGIN", args)
                with self.assertRaises(FspError):
                    other.request("LOGIN", {**args, "password": wrong})
                with self.assertRaises(FspError):
                    other.request("REGISTER", args)
                entries = alice.request("LOG_LIST", {})["entries"]
                self.assertEqual([row["op"] for row in entries], ["LOGIN"])
                self.assertIsNone(entries[0]["path"])
                self.assertEqual(alice.request("LOG_LIST", {})["entries"], entries)
                with sqlite3.connect(server.data_dir / "app.db") as db:
                    failures = db.execute("""
                        SELECT user_id, op, path FROM activity_log
                        WHERE outcome='error' AND op IN ('LOGIN', 'REGISTER') ORDER BY id
                    """).fetchall()
                    self.assertEqual(failures, [(None, "LOGIN", None), (None, "REGISTER", None)])
                    dump = "\n".join(db.iterdump())
                    self.assertNotIn(password, dump)
                    self.assertNotIn(wrong, dump)
            finally:
                alice.close()
                other.close()

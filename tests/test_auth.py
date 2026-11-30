import sqlite3
import unittest

from client.errors import FspError
from support import RunningServer


class AuthTests(unittest.TestCase):
    def test_register_rolls_back_when_root_creation_fails(self):
        with RunningServer() as server:
            conn = server.connection()
            try:
                with sqlite3.connect(server.data_dir / "app.db") as db:
                    db.execute("""
                        CREATE TRIGGER reject_root BEFORE INSERT ON resources
                        WHEN NEW.parent_id IS NULL
                        BEGIN SELECT RAISE(ABORT, 'root creation failed'); END
                    """)
                args = {"username": "alice", "password": "test-password-123"}
                with self.assertRaises(FspError):
                    conn.request("REGISTER", args)
                with sqlite3.connect(server.data_dir / "app.db") as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM users").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT count(*) FROM resources").fetchone()[0], 0)
                    db.execute("DROP TRIGGER reject_root")
                conn.request("REGISTER", args)
                self.assertEqual(conn.request("LOGIN", args)["username"], "alice")
            finally:
                conn.close()

    def test_duplicate_login_requires_correct_credentials(self):
        with RunningServer() as server:
            alice, other = server.connection(), server.connection()
            try:
                args = {"username": "alice", "password": "test-password-123"}
                alice.request("REGISTER", args)
                alice.request("LOGIN", args)
                with self.assertRaises(FspError) as error:
                    other.request("LOGIN", {**args, "password": "wrong-password"})
                self.assertEqual(error.exception.code, "AUTH_FAILED")
                with self.assertRaises(FspError) as error:
                    other.request("LOGIN", args)
                self.assertEqual(error.exception.code, "ALREADY_LOGGED_IN")
                self.assertEqual(alice.request("PWD", {}), {"cwd": "/"})
            finally:
                alice.close()
                other.close()

import unittest

from client.errors import FspError
from support import RunningServer


class AclTests(unittest.TestCase):
    def test_acl_versions_and_invalid_grants(self):
        with RunningServer() as server:
            alice, bob = server.connection(), server.connection()
            try:
                for conn, name in ((alice, "alice"), (bob, "bob")):
                    args = {"username": name, "password": "test-password-123"}
                    conn.request("REGISTER", args)
                    conn.request("LOGIN", args)
                entry = alice.request("MKDIR", {"path": "/docs"})["entry"]
                args = {"path": "/docs", "user": "bob", "access": "read"}
                for invalid, code in (({"path": "/"}, "INVALID_PATH"),
                                      ({"user": "alice"}, "INVALID_REQUEST"),
                                      ({"user": "missing"}, "NOT_FOUND")):
                    with self.assertRaises(FspError) as error:
                        alice.request("ACL_SET", {**args, **invalid})
                    self.assertEqual(error.exception.code, code)
                guard = {"expected_id": entry["id"], "expected_version": entry["version"]}
                alice.request("ACL_SET", {**args, **guard})
                with self.assertRaises(FspError) as error:
                    alice.request("ACL_SET", {**args, **guard, "access": "none"})
                self.assertEqual(error.exception.code, "STALE_RESOURCE")
                alias = f"/shared/alice/{entry['id']}"
                self.assertEqual(bob.request("ACL_GET", {"path": alias}), {"access": "read", "grants": []})
                current = alice.request("STAT", {"path": "/docs"})["entry"]
                self.assertEqual(current["version"], entry["version"] + 1)
                self.assertEqual(alice.request("ACL_GET", {"path": "/docs"})["grants"],
                                 [{"user": "bob", "access": "read"}])
            finally:
                alice.close()
                bob.close()

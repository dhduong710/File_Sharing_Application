import unittest
from mocks.run_module import run_module


class AclModuleTests(unittest.TestCase):
    def test_inheritance_revoke_direct_alias_and_guard(self):
        run_module("acl")

    def test_real_server_sharing(self):
        from mocks.integration_support import real_server, register_login
        with real_server() as connect:
            from client.errors import FspError
            alice, bob = connect(), connect()
            register_login(alice, "alice")
            register_login(bob, "bob")
            entry = alice.request("MKDIR", {"path": "/docs"})["entry"]
            alias = f"/shared/alice/{entry['id']}"
            with self.assertRaises(FspError):
                bob.request("LIST", {"path": alias})
            alice.request("ACL_SET", {"path": "/docs", "user": "bob", "access": "read"})
            self.assertEqual(bob.request("ACL_GET", {"path": alias}), {"access": "read", "grants": []})
            with self.assertRaises(FspError) as caught:
                bob.request("MKDIR", {"path": alias + "/child"})
            self.assertEqual(caught.exception.code, "ACCESS_DENIED")
            alice.request("ACL_SET", {"path": "/docs", "user": "bob", "access": "read_write"})
            bob.request("MKDIR", {"path": alias + "/child"})
            alice.request("ACL_SET", {"path": "/docs", "user": "bob", "access": "none"})
            with self.assertRaises(FspError):
                bob.request("LIST", {"path": alias})

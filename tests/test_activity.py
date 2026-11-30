import unittest
from mocks.run_module import run_module


class ActivityModuleTests(unittest.TestCase):
    def test_private_redacted_paginated_activity(self):
        run_module("activity")

    def test_real_server_log_privacy(self):
        from mocks.integration_support import real_server, register_login
        with real_server() as connect:
            alice, bob = connect(), connect()
            register_login(alice, "alice")
            register_login(bob, "bob")
            alice.request("MKDIR", {"path": "/alice_private"})
            first = alice.request("LOG_LIST", {})["entries"]
            second = alice.request("LOG_LIST", {})["entries"]
            self.assertEqual(first, second)
            self.assertTrue(any(row["op"] == "MKDIR" for row in first))
            self.assertFalse(any(row["op"] == "MKDIR" for row in bob.request("LOG_LIST", {})["entries"]))
            self.assertNotIn("password123", str(first))

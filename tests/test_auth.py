import unittest
from mocks.run_module import run_module


class AuthModuleTests(unittest.TestCase):
    def test_registration_login_and_atomic_session_claim(self):
        run_module("auth")

    def test_real_server_sessions(self):
        from mocks.integration_support import real_server, register_login
        with real_server() as connect:
            from client.errors import FspError
            alice, bob, duplicate = connect(), connect(), connect()
            register_login(alice, "alice")
            register_login(bob, "bob")
            with self.assertRaises(FspError) as caught:
                duplicate.request("LOGIN", {"username": "alice", "password": "password123"})
            self.assertEqual(caught.exception.code, "ALREADY_LOGGED_IN")
            self.assertEqual(alice.request("PWD", {})["cwd"], "/")
            self.assertEqual(bob.request("PWD", {})["cwd"], "/")
            alice.request("LOGOUT", {})
            import time
            for attempt in range(20):
                try:
                    duplicate.request("LOGIN", {"username": "alice", "password": "password123"})
                    break
                except FspError as exc:
                    if exc.code != "ALREADY_LOGGED_IN" or attempt == 19:
                        raise
                    time.sleep(0.05)

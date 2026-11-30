"""Test-only GUI controller; run with a desktop display or xvfb-run."""
import sys
import types
import tkinter as tk
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
models = types.ModuleType("client.models")
models.Entry = dict
models.SessionData = dict
sys.modules["client.models"] = models
controller_module = types.ModuleType("client.controller")


class FakeController:
    host = "127.0.0.1"
    port = 9090
    session = None
    connected = False

    def __init__(self):
        self.calls = []

    def is_busy(self):
        return False

    def set_session(self, data):
        self.session = data

    def connect(self, host, port):
        self.connected = True

    def close(self):
        self.connected = False

    def submit(self, job, on_success, on_error):
        try:
            on_success(job(self, None, None, None))
        except Exception as exc:
            on_error(exc)
            raise
        return 1

    def request(self, op, args):
        self.calls.append((op, args.copy() if op not in ("LOGIN", "REGISTER") else {}))
        if op == "LOGIN":
            return {"user_id": 1, "username": "alice", "session_id": "0000000000000001", "cwd": "/"}
        if op == "REGISTER":
            return {"user_id": 1}
        if op == "ACL_GET":
            return {"access": "owner", "grants": [{"user": "bob", "access": "read"}]}
        if op == "LOG_LIST":
            return {"entries": [{"id": 1, "ts_utc": "2026-11-30T00:00:00Z", "op": "LOGIN", "path": None,
                                 "outcome": "ok", "code": None, "bytes": None}], "next_cursor": None}
        if op in ("ACL_SET", "LOGOUT"):
            return {}
        raise AssertionError(op)


controller_module.AppController = FakeController
sys.modules["client.controller"] = controller_module
from client.account_view import AccountView
from client.sharing_view import SharingView
from client.activity_view import ActivityView


def main():
    root = tk.Tk()
    root.withdraw()
    controller = FakeController()
    events = []
    account = AccountView(root, controller, lambda _: events.append("login"), lambda: events.append("logout"))
    sharing = SharingView(root, controller, lambda: events.append("changed"))
    activity = ActivityView(root, controller)
    account.username.set("alice")
    account.password.set("password123")
    account._authenticate("REGISTER")
    assert controller.session is None
    account.password.set("password123")
    account._authenticate("LOGIN")
    assert controller.session and account.password.get() == "" and events == ["login"]
    sharing.set_entry({"id": 3, "version": 1, "path": "/docs", "type": "dir", "size": 0,
                       "name": "docs", "owner": "alice", "access": "owner"})
    sharing._load()
    assert len(sharing.grants.get_children()) == 1
    sharing.user.set("bob")
    sharing.level.set("none")
    sharing._apply()
    assert controller.calls[-1] == ("ACL_SET", {"path": "/docs", "user": "bob", "access": "none",
                                               "expected_id": 3, "expected_version": 1})
    assert "changed" in events
    activity.refresh()
    assert len(activity.rows.get_children()) == 1
    account._logout()
    assert controller.session is None and "logout" in events
    activity._tick()
    assert not activity.rows.get_children()
    root.destroy()
    print("GUI smoke test passed (fake controller)")


if __name__ == "__main__":
    main()

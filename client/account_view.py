import tkinter as tk
from tkinter import ttk

from .ui_common import Panel


class AccountView(Panel):
    def __init__(self, parent, controller, on_login, on_logout):
        super().__init__(parent, controller)
        self.on_login = on_login
        self.on_logout = on_logout
        self.username = tk.StringVar(master=self)
        self.password = tk.StringVar(master=self)

        ttk.Label(self, text=f"Server: {controller.host}:{controller.port}").grid(
            row=0, column=0, columnspan=7, sticky="w"
        )
        ttk.Label(self, text="Username").grid(row=1, column=0)
        self.user_input = ttk.Entry(self, textvariable=self.username, width=20)
        self.user_input.grid(row=1, column=1, padx=6)
        ttk.Label(self, text="Password").grid(row=1, column=2)
        self.password_input = ttk.Entry(self, textvariable=self.password, show="*", width=24)
        self.password_input.grid(row=1, column=3, padx=6)
        self.login_button = ttk.Button(self, text="Log in", command=self.login)
        self.register_button = ttk.Button(self, text="Register", command=self.register)
        self.logout_button = ttk.Button(self, text="Log out", command=self.logout)
        for column, button in enumerate((self.login_button, self.register_button, self.logout_button), 4):
            button.grid(row=1, column=column, padx=4)
        ttk.Label(self, textvariable=self.status, wraplength=850).grid(
            row=2, column=0, columnspan=7, sticky="w", pady=4
        )
        self.password_input.bind("<Return>", lambda _: self.login())

    def error(self, error):
        messages = {
            "AUTH_FAILED": "Invalid username or password.",
            "ALREADY_LOGGED_IN": "Account already logged in. Log out the other device or retry after timeout.",
            "ALREADY_EXISTS": "Username already registered.",
        }
        message = messages.get(getattr(error, "code", None))
        if message:
            self.status.set(message)
        else:
            super().error(error)

    def authenticate(self, op):
        if not self.ready(False) or self.controller.session:
            return
        user, password = self.username.get(), self.password.get()
        if not (3 <= len(user) <= 32 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in user)):
            self.status.set("Username must contain 3–32 lowercase letters, digits or underscores.")
            return
        try:
            valid = 8 <= len(password.encode("utf-8")) <= 128 and "\0" not in password
        except UnicodeError:
            valid = False
        if not valid:
            self.status.set("Password must contain 8–128 UTF-8 bytes.")
            return
        self.password.set("")
        host, port = self.controller.host, self.controller.port

        def job(conn, service, progress, cancel):
            if not conn.connected:
                conn.connect(host, port)
            return conn.request(op, {"username": user, "password": password})

        def success(data):
            if op == "LOGIN":
                self.controller.set_session(data)
                self.status.set(f"Logged in as {data['username']}")
                self.on_login(data)
            else:
                self.status.set("Account created. You can now log in.")

        self.submit(job, success, authenticated=False)

    def login(self):
        self.authenticate("LOGIN")

    def register(self):
        self.authenticate("REGISTER")

    def logout(self):
        if not self.ready():
            return

        def job(conn, service, progress, cancel):
            try:
                conn.request("LOGOUT", {})
            finally:
                conn.close()

        def success(_):
            self.controller.set_session(None)
            self.status.set("Logged out.")
            self.on_logout()

        self.submit(job, success)

from tkinter import ttk, StringVar, messagebox
from typing import Callable

from .controller import AppController
from .models import SessionData


class AccountView(ttk.Frame):
    def __init__(self, parent, controller: AppController,
                 on_login: Callable[[SessionData], None],
                 on_logout: Callable[[], None]):
        super().__init__(parent)
        self.controller = controller
        self.on_login = on_login
        self.on_logout = on_logout
        self.username = StringVar(master=self)
        self.password = StringVar(master=self)
        self.status = StringVar(master=self)
        ttk.Label(self, text="Username").grid(row=0, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.username).grid(row=0, column=1, sticky="ew")
        ttk.Label(self, text="Password").grid(row=1, column=0, sticky="w")
        self.password_entry = ttk.Entry(self, textvariable=self.password, show="*")
        self.password_entry.grid(row=1, column=1, sticky="ew")
        self.password_entry.bind("<Return>", lambda _: self._authenticate("LOGIN"))
        self.login_button = ttk.Button(self, text="Login", command=lambda: self._authenticate("LOGIN"))
        self.register_button = ttk.Button(self, text="Register", command=lambda: self._authenticate("REGISTER"))
        self.logout_button = ttk.Button(self, text="Logout", command=self._logout)
        self.login_button.grid(row=2, column=0, sticky="ew")
        self.register_button.grid(row=2, column=1, sticky="ew")
        self.logout_button.grid(row=2, column=2, sticky="ew")
        ttk.Label(self, textvariable=self.status, wraplength=350).grid(row=3, column=0, columnspan=3, sticky="w")
        self.columnconfigure(1, weight=1)
        self._session_id = None
        self._update_controls()

    def _update_controls(self):
        session = self.controller.session
        busy = self.controller.is_busy()
        self.login_button.configure(state="disabled" if session or busy else "normal")
        self.register_button.configure(state="disabled" if session or busy else "normal")
        self.logout_button.configure(state="normal" if session and not busy else "disabled")
        sid = session["session_id"] if session else None
        if sid != self._session_id:
            self._session_id = sid
            self.status.set(f"Signed in as {session['username']}" if session else "Signed out.")
        self.after(100, self._update_controls)

    def _error(self, exc):
        code = getattr(exc, "code", "")
        messages = {
            "AUTH_FAILED": "Invalid username or password.",
            "ALREADY_LOGGED_IN": "This account is already signed in. Log out the other device or retry after its session expires.",
            "ALREADY_EXISTS": "This username is already registered.",
        }
        self.status.set(messages.get(code, str(exc)))
        messagebox.showerror("Account", self.status.get(), parent=self)

    def _authenticate(self, op):
        if self.controller.is_busy() or self.controller.session:
            return
        user, password = self.username.get(), self.password.get()
        if not (3 <= len(user) <= 32 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_" for c in user)):
            self._error(ValueError("Username must contain 3–32 lowercase letters, digits or underscores."))
            return
        try:
            valid = 8 <= len(password.encode("utf-8")) <= 128 and "\0" not in password
        except UnicodeError:
            valid = False
        if not valid:
            self._error(ValueError("Password must contain 8–128 UTF-8 bytes."))
            return
        self.password.set("")
        host, port = self.controller.host, self.controller.port

        def job(conn, svc, progress, cancel):
            if not conn.connected:
                conn.connect(host, port)
            return conn.request(op, {"username": user, "password": password})

        def success(data):
            if op == "LOGIN":
                self.controller.set_session(data)
                self.status.set(f"Signed in as {data['username']}")
                self.on_login(data)
            else:
                self.status.set("Account created. Please sign in.")

        try:
            self.controller.submit(job, success, self._error)
        except RuntimeError as exc:
            self._error(exc)

    def _logout(self):
        if self.controller.is_busy() or not self.controller.session:
            return

        def job(conn, svc, progress, cancel):
            try:
                if conn.connected:
                    return conn.request("LOGOUT", {})
            finally:
                conn.close()

        def finish(_):
            self.controller.set_session(None)
            self.status.set("Signed out.")
            self.on_logout()

        def failed(exc):
            finish(None)
            self._error(exc)

        try:
            self.controller.submit(job, finish, failed)
        except RuntimeError as exc:
            self._error(exc)

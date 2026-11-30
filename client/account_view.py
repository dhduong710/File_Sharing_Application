import tkinter as tk
from tkinter import ttk
from .ui_common import Panel


class AccountView(Panel):
    def __init__(self, parent, controller, on_login, on_logout):
        super().__init__(parent, controller)
        self.on_login, self.on_logout = on_login, on_logout
        self.username, self.password = tk.StringVar(), tk.StringVar()
        ttk.Label(self, text=f'Server: {controller.host}:{controller.port}').grid(row=0, column=0, columnspan=4, sticky='w')
        ttk.Label(self, text='Username').grid(row=1, column=0)
        self.user_input = ttk.Entry(self, textvariable=self.username, width=20)
        self.user_input.grid(row=1, column=1, padx=6)
        ttk.Label(self, text='Password').grid(row=1, column=2)
        self.password_input = ttk.Entry(self, textvariable=self.password, show='•', width=24)
        self.password_input.grid(row=1, column=3, padx=6)
        self.login_button = ttk.Button(self, text='Log in', command=self.login)
        self.login_button.grid(row=1, column=4, padx=4)
        self.register_button = ttk.Button(self, text='Register', command=self.register)
        self.register_button.grid(row=1, column=5, padx=4)
        self.logout_button = ttk.Button(self, text='Log out', command=self.logout)
        self.logout_button.grid(row=1, column=6, padx=4)
        ttk.Label(self, textvariable=self.status).grid(row=2, column=0, columnspan=7, sticky='w', pady=4)
        self.password_input.bind('<Return>', lambda _: self.login())

    def authenticate(self, op):
        if not self.ready(False): return
        if self.controller.session: self.status.set('Already logged in.'); return
        user, password = self.username.get(), self.password.get()
        self.password.set('')
        host, port = self.controller.host, self.controller.port
        def job(conn, service, progress, cancel):
            if not conn.connected: conn.connect(host, port)
            return conn.request(op, dict(username=user, password=password))
        def success(data):
            if op == 'LOGIN':
                self.controller.set_session(data)
                self.status.set('Logged in as ' + data['username'])
                self.on_login(data)
            else: self.status.set('Account created. You can now log in.')
        self.submit(job, success, authenticated=False)

    def login(self): self.authenticate('LOGIN')
    def register(self): self.authenticate('REGISTER')

    def logout(self):
        if not self.ready(): return
        def job(conn, service, progress, cancel):
            try: conn.request('LOGOUT', {})
            finally: conn.close()
        def success(_):
            self.controller.set_session(None)
            self.status.set('Logged out')
            self.on_logout()
        self.submit(job, success)

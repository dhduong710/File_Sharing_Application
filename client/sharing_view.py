from tkinter import ttk, StringVar, messagebox
from typing import Callable

from .controller import AppController
from .models import Entry


class SharingView(ttk.Frame):
    def __init__(self, parent, controller: AppController,
                 on_changed: Callable[[], None]):
        super().__init__(parent)
        self.controller = controller
        self.on_changed = on_changed
        self.entry = None
        self.generation = 0
        self.session_id = None
        self.pending = False
        self.access = None
        self.status = StringVar(master=self, value="Select a resource.")
        self.user = StringVar(master=self)
        self.level = StringVar(master=self, value="read")
        ttk.Label(self, textvariable=self.status, wraplength=350).grid(row=0, column=0, columnspan=3, sticky="w")
        self.grants = ttk.Treeview(self, columns=("user", "access"), show="headings", height=5)
        for col in ("user", "access"):
            self.grants.heading(col, text=col.title())
            self.grants.column(col, width=110)
        self.grants.grid(row=1, column=0, columnspan=3, sticky="nsew")
        self.grants.bind("<<TreeviewSelect>>", self._select_grant)
        self.user_entry = ttk.Entry(self, textvariable=self.user)
        self.user_entry.grid(row=2, column=0, sticky="ew")
        self.level_entry = ttk.Combobox(self, textvariable=self.level,
                                        values=("read", "read_write", "none", "inherit"), state="readonly")
        self.level_entry.grid(row=2, column=1, sticky="ew")
        self.apply = ttk.Button(self, text="Apply", command=self._apply)
        self.apply.grid(row=2, column=2, sticky="ew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._tick()

    def _clear_grants(self):
        for item in self.grants.get_children():
            self.grants.delete(item)
        self.user.set("")
        self.level.set("read")
        self.access = None

    def _select_grant(self, _):
        selected = self.grants.selection()
        if selected:
            user, level = self.grants.item(selected[0], "values")
            self.user.set(user)
            self.level.set(level)

    def set_entry(self, entry: Entry | None) -> None:
        self.generation += 1
        self.entry = dict(entry) if entry else None
        session = self.controller.session
        self.session_id = session["session_id"] if session else None
        self._clear_grants()
        self.pending = bool(entry and entry["id"] and self.controller.session)
        self.status.set("Loading permissions…" if self.pending else "Select a real resource.")

    def _tick(self):
        session = self.controller.session
        sid = session["session_id"] if session else None
        if sid != self.session_id and self.entry is not None:
            self.set_entry(None)
        if self.pending and not self.controller.is_busy():
            self._load()
        editable = bool(self.entry and self.access == "owner" and self.entry["path"] != "/" and not self.controller.is_busy())
        self.apply.configure(state="normal" if editable else "disabled")
        self.user_entry.configure(state="normal" if editable else "disabled")
        self.level_entry.configure(state="readonly" if editable else "disabled")
        self.after(100, self._tick)

    def _args(self):
        entry = self.entry
        return {"path": entry["path"], "expected_id": entry["id"], "expected_version": entry["version"]}

    def _load(self):
        if not self.entry or not self.controller.session:
            self.pending = False
            return
        args, generation = self._args(), self.generation
        self.pending = False

        def success(data):
            if generation != self.generation or not self.controller.session:
                return
            self._clear_grants()
            self.access = data["access"]
            self.status.set(f"Effective access: {self.access}")
            for grant in data["grants"]:
                self.grants.insert("", "end", values=(grant["user"], grant["access"]))

        def error(exc):
            if generation == self.generation:
                self._clear_grants()
                self.status.set(str(exc))

        try:
            self.controller.submit(lambda conn, svc, progress, cancel: conn.request("ACL_GET", args), success, error)
        except RuntimeError:
            self.pending = True

    def _apply(self):
        if not self.entry or self.access != "owner" or self.entry["path"] == "/" or self.controller.is_busy() or not self.controller.session:
            return
        user = self.user.get()
        if not user:
            messagebox.showerror("Sharing", "Enter a username.", parent=self)
            return
        args = self._args() | {"user": user, "access": self.level.get()}
        generation = self.generation

        def success(_):
            if generation == self.generation:
                self.set_entry(None)
                self.status.set("Permissions updated. Refreshing resources…")
            self.on_changed()

        def error(exc):
            if generation == self.generation:
                self._clear_grants()
                self.status.set(str(exc))
            messagebox.showerror("Sharing", str(exc), parent=self)

        try:
            self.controller.submit(lambda conn, svc, progress, cancel: conn.request("ACL_SET", args), success, error)
        except RuntimeError as exc:
            error(exc)

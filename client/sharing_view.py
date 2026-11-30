import tkinter as tk
from tkinter import ttk

from .ui_common import Panel, guard


class SharingView(Panel):
    def __init__(self, parent, controller, on_changed):
        super().__init__(parent, controller)
        self.entry = None
        self.on_changed = on_changed
        self.generation = 0
        self.title = tk.StringVar(master=self, value="Select a file or folder in Browse")
        self.user = tk.StringVar(master=self)
        self.access = tk.StringVar(master=self, value="read")

        ttk.Label(self, textvariable=self.title).pack(anchor="w")
        ttk.Button(self, text="Load permissions", command=self.refresh).pack(anchor="w", pady=6)
        self.tree = ttk.Treeview(self, columns=("access",), selectmode="browse")
        self.tree.heading("#0", text="User")
        self.tree.heading("access", text="Permission")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.select_grant)
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=8)
        ttk.Label(bar, text="User").pack(side="left")
        ttk.Entry(bar, textvariable=self.user).pack(side="left", padx=6)
        ttk.Combobox(
            bar, textvariable=self.access, values=("read", "read_write", "none", "inherit"),
            state="readonly", width=14
        ).pack(side="left")
        self.apply_button = ttk.Button(bar, text="Apply", command=self.apply)
        self.apply_button.pack(side="left", padx=6)
        ttk.Label(self, text="none denies access; inherit removes the explicit permission.").pack(anchor="w")
        ttk.Label(self, textvariable=self.status).pack(anchor="w")
        self.set_entry(None)

    def select_grant(self, _):
        selected = self.tree.selection()
        if selected:
            row = self.tree.item(selected[0])
            self.user.set(row["text"])
            self.access.set(row["values"][0])

    def set_entry(self, entry):
        self.generation += 1
        self.entry = dict(entry) if entry else None
        self.tree.delete(*self.tree.get_children())
        self.title.set(entry["path"] if entry else "Select a file or folder in Browse")
        self.status.set("")
        self.user.set("")
        self.access.set("read")
        editable = entry and entry["id"] and entry["access"] == "owner" and entry["path"] != "/"
        self.apply_button.configure(state="normal" if editable else "disabled")

    def refresh(self):
        entry = self.entry
        if not entry or not entry["id"]:
            self.status.set("Select a real resource.")
            return
        generation = self.generation

        def success(data):
            if generation != self.generation or not self.controller.session:
                return
            self.tree.delete(*self.tree.get_children())
            for grant in data["grants"]:
                self.tree.insert("", "end", text=grant["user"], values=(grant["access"],))
            self.status.set(f"Your access: {data['access']}")

        args = {"path": entry["path"], **guard(entry)}
        self.submit(lambda conn, svc, progress, cancel: conn.request("ACL_GET", args), success)

    def apply(self):
        entry = self.entry
        if not entry or not entry["id"] or entry["path"] == "/" or entry["access"] != "owner":
            self.status.set("Select an owned file or folder other than the root.")
            return
        user = self.user.get()
        if not user:
            self.status.set("Enter a username.")
            return
        args = {"path": entry["path"], "user": user, "access": self.access.get(), **guard(entry)}

        def success(_):
            self.set_entry(None)
            self.on_changed()

        self.submit(lambda conn, svc, progress, cancel: conn.request("ACL_SET", args), success)

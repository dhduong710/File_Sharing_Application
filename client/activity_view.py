from tkinter import ttk

from .ui_common import Panel


class ActivityView(Panel):
    def __init__(self, parent, controller):
        super().__init__(parent, controller)
        self.cursor = None
        self.generation = 0
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        ttk.Button(bar, text="Refresh activity", command=self.refresh).pack(side="left")
        ttk.Button(bar, text="More", command=self.more).pack(side="left", padx=6)
        self.fields = ("ts_utc", "op", "path", "outcome", "code", "bytes")
        table = ttk.Frame(self)
        table.pack(fill="both", expand=True, pady=8)
        self.tree = ttk.Treeview(table, columns=self.fields, show="headings")
        titles = ("Time (UTC)", "Operation", "Path", "Outcome", "Error", "Bytes")
        for field, title in zip(self.fields, titles):
            self.tree.heading(field, text=title)
            self.tree.column(field, width=155 if field in ("ts_utc", "path") else 100)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        ttk.Label(self, textvariable=self.status).pack(anchor="w")

    def clear(self):
        self.generation += 1
        self.tree.delete(*self.tree.get_children())
        self.cursor = None
        self.status.set("")

    def refresh(self):
        self.load(0, reset=True)

    def more(self):
        if self.cursor is not None:
            self.load(self.cursor, reset=False)

    def load(self, cursor, reset):
        if not self.ready():
            return
        generation = self.generation
        sid = self.controller.session["session_id"]

        def success(data):
            session = self.controller.session
            if generation != self.generation or not session or session["session_id"] != sid:
                return
            if reset:
                self.tree.delete(*self.tree.get_children())
            for entry in data["entries"]:
                values = tuple("" if entry[key] is None else entry[key] for key in self.fields)
                self.tree.insert("", "end", values=values)
            self.cursor = data["next_cursor"]
            self.status.set("More entries available" if self.cursor is not None else "End of activity")

        args = {"cursor": cursor, "limit": 100}
        self.submit(lambda conn, svc, progress, cancel: conn.request("LOG_LIST", args), success)

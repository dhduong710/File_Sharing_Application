from tkinter import ttk, StringVar

from .controller import AppController


class ActivityView(ttk.Frame):
    def __init__(self, parent, controller: AppController):
        super().__init__(parent)
        self.controller = controller
        self.status = StringVar(master=self, value="Sign in to view activity.")
        self.cursor = None
        self.session_id = None
        self.generation = 0
        self.refresh_button = ttk.Button(self, text="Refresh", command=self.refresh)
        self.refresh_button.grid(row=0, column=0, sticky="w")
        self.next_button = ttk.Button(self, text="Next page", command=self._next)
        self.next_button.grid(row=0, column=1, sticky="w")
        columns = ("ts_utc", "op", "path", "outcome", "code", "bytes")
        self.rows = ttk.Treeview(self, columns=columns, show="headings", height=8)
        for col, title in zip(columns, ("Time (UTC)", "Operation", "Path", "Outcome", "Error", "Bytes")):
            self.rows.heading(col, text=title)
            self.rows.column(col, width=140 if col in ("ts_utc", "path") else 85)
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.rows.yview)
        self.rows.configure(yscrollcommand=scroll.set)
        self.rows.grid(row=1, column=0, columnspan=2, sticky="nsew")
        scroll.grid(row=1, column=2, sticky="ns")
        ttk.Label(self, textvariable=self.status).grid(row=2, column=0, columnspan=2, sticky="w")
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)
        self._tick()

    def _clear(self):
        for row in self.rows.get_children():
            self.rows.delete(row)
        self.cursor = None

    def _tick(self):
        session = self.controller.session
        sid = session["session_id"] if session else None
        if sid != self.session_id:
            self.session_id = sid
            self.generation += 1
            self._clear()
            self.status.set("Click Refresh to view activity." if sid else "Sign in to view activity.")
        idle = bool(sid and not self.controller.is_busy())
        self.refresh_button.configure(state="normal" if idle else "disabled")
        self.next_button.configure(state="normal" if idle and self.cursor is not None else "disabled")
        self.after(100, self._tick)

    def refresh(self) -> None:
        self._load(0)

    def _next(self):
        if self.cursor is not None:
            self._load(self.cursor)

    def _load(self, cursor):
        session = self.controller.session
        if not session or self.controller.is_busy():
            return
        sid = session["session_id"]
        if sid != self.session_id:
            self.session_id = sid
            self._clear()
        self.generation += 1
        generation = self.generation
        self.status.set("Loading activity…")

        def current():
            active = self.controller.session
            return active and active["session_id"] == sid and generation == self.generation

        def success(data):
            if not current():
                return
            self._clear()
            for row in data["entries"]:
                values = tuple("" if row[key] is None else row[key] for key in ("ts_utc", "op", "path", "outcome", "code", "bytes"))
                self.rows.insert("", "end", values=values)
            self.cursor = data["next_cursor"]
            self.status.set(f"Showing {len(data['entries'])} entries from offset {cursor}.")

        def error(exc):
            if current():
                self.status.set(str(exc))

        try:
            self.controller.submit(lambda conn, svc, progress, cancel: conn.request("LOG_LIST", {"cursor": cursor, "limit": 100}), success, error)
        except RuntimeError as exc:
            error(exc)

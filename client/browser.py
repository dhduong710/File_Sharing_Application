import tkinter as tk
from tkinter import ttk
from .ui_common import Panel, pages


class BrowserView(Panel):
    def __init__(self, parent, controller, on_selected):
        super().__init__(parent, controller)
        self.on_selected = on_selected
        self.entries = {}
        # Only a successful server navigation changes cwd. Editing the address
        # must not redirect mkdir/upload defaults before the user presses Go.
        self.cwd = tk.StringVar(value='/')
        self.address = tk.StringVar(value='/')
        bar = ttk.Frame(self); bar.pack(fill='x')
        ttk.Button(bar, text='Up', command=lambda: self.navigate('..')).pack(side='left')
        address_input = ttk.Entry(bar, textvariable=self.address)
        address_input.pack(side='left', fill='x', expand=True, padx=6)
        address_input.bind('<Return>', lambda _: self.navigate(self.address.get()))
        ttk.Button(bar, text='Go', command=lambda: self.navigate(self.address.get())).pack(side='left')
        ttk.Button(bar, text='Refresh', command=self.refresh).pack(side='left', padx=6)
        self.tree = ttk.Treeview(self, columns=('type', 'size', 'owner', 'access'), selectmode='browse')
        self.tree.heading('#0', text='Name'); self.tree.column('#0', width=300)
        for field in ('type', 'size', 'owner', 'access'):
            self.tree.heading(field, text=field.title()); self.tree.column(field, width=95)
        self.tree.pack(fill='both', expand=True, pady=8)
        self.tree.bind('<<TreeviewSelect>>', lambda _: self.on_selected(self.selected()))
        self.tree.bind('<Double-1>', self.open_selected)
        ttk.Label(self, textvariable=self.status).pack(anchor='w')

    def selected(self):
        selection = self.tree.selection()
        return self.entries.get(selection[0]) if selection else None

    def clear(self):
        self.tree.delete(*self.tree.get_children()); self.entries.clear(); self.cwd.set('/'); self.address.set('/')
        self.status.set('')
        self.on_selected(None)

    def error(self, error):
        self.address.set(self.cwd.get())
        super().error(error)

    def open_selected(self, _=None):
        entry = self.selected()
        if entry and entry['type'] == 'dir': self.navigate(entry['path'])

    def navigate(self, path): self.refresh(path)

    def refresh(self, path=None):
        def job(conn, service, progress, cancel):
            if path is not None: conn.request('CD', {'path': path})
            cwd = conn.request('PWD', {})['cwd']
            return cwd, pages(conn, 'LIST', {'path':cwd}, cancel)
        def success(result):
            cwd, entries = result
            self.clear(); self.cwd.set(cwd); self.address.set(cwd)
            for i, entry in enumerate(entries):
                iid = str(i); self.entries[iid] = entry
                self.tree.insert('', 'end', iid=iid, text=entry['name'], values=tuple(entry[k] for k in ('type','size','owner','access')))
            self.status.set(f'{len(entries)} entries')
        self.submit(job, success)

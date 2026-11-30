import tkinter as tk
from tkinter import ttk
from .ui_common import Panel, pages


class SearchView(Panel):
    def __init__(self, parent, controller, on_download):
        super().__init__(parent, controller)
        self.on_download, self.entries = on_download, {}
        self.query, self.base = tk.StringVar(), tk.StringVar(value='/')
        bar=ttk.Frame(self); bar.pack(fill='x')
        ttk.Label(bar,text='Filename contains').pack(side='left')
        ttk.Entry(bar,textvariable=self.query).pack(side='left',padx=6)
        ttk.Label(bar,text='Within').pack(side='left')
        ttk.Entry(bar,textvariable=self.base).pack(side='left',fill='x',expand=True,padx=6)
        ttk.Button(bar,text='Search',command=self.search).pack(side='left')
        ttk.Button(bar,text='Download selected',command=self.download).pack(side='left',padx=6)
        self.tree=ttk.Treeview(self,columns=('size','owner'),selectmode='browse')
        self.tree.heading('#0',text='Path'); self.tree.column('#0',width=500)
        for c in ('size','owner'): self.tree.heading(c,text=c.title())
        self.tree.pack(fill='both',expand=True,pady=8)
        ttk.Label(self,textvariable=self.status).pack(anchor='w')

    def clear_results(self):
        self.tree.delete(*self.tree.get_children()); self.entries.clear()

    def clear(self):
        self.clear_results(); self.query.set(''); self.base.set('/')
        self.status.set('')

    def search(self):
        if not self.ready(): return
        args=dict(query=self.query.get(),base_path=self.base.get())
        # A failed new query must not leave the previous query's downloadable
        # selections displayed under the new query/base path.
        self.clear_results()
        def success(entries):
            self.clear_results()
            for i,e in enumerate(entries):
                self.entries[str(i)]=e
                self.tree.insert('','end',iid=str(i),text=e['path'],values=(e['size'],e['owner']))
            self.status.set(f'{len(entries)} files')
        self.submit(lambda conn,svc,p,c:pages(conn,'SEARCH',args,c),success)

    def download(self):
        selected=self.tree.selection()
        if selected and self.ready(): self.on_download(self.entries[selected[0]])

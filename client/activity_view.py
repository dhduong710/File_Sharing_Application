from tkinter import ttk
from .ui_common import Panel


class ActivityView(Panel):
    def __init__(self,parent,controller):
        super().__init__(parent,controller)
        self.cursor=None
        bar=ttk.Frame(self); bar.pack(fill='x')
        ttk.Button(bar,text='Refresh activity',command=self.refresh).pack(side='left')
        ttk.Button(bar,text='More',command=self.more).pack(side='left',padx=6)
        fields=('time','operation','path','outcome','code','bytes')
        self.tree=ttk.Treeview(self,columns=fields,show='headings')
        for f in fields: self.tree.heading(f,text=f.title()); self.tree.column(f,width=130)
        self.tree.pack(fill='both',expand=True,pady=8)
        ttk.Label(self,textvariable=self.status).pack(anchor='w')

    def clear(self):
        self.tree.delete(*self.tree.get_children()); self.cursor=None; self.status.set('')

    def refresh(self): self.load(0,True)
    def more(self):
        if self.cursor is not None: self.load(self.cursor,False)

    def load(self,cursor,reset):
        def success(data):
            if reset: self.clear()
            for e in data['entries']:
                self.tree.insert('','end',values=tuple(e[k] if e[k] is not None else '' for k in ('ts_utc','op','path','outcome','code','bytes')))
            self.cursor=data['next_cursor']
            self.status.set('More entries available' if self.cursor is not None else 'End of activity')
        self.submit(lambda conn,svc,p,c:conn.request('LOG_LIST',dict(cursor=cursor,limit=100)),success)

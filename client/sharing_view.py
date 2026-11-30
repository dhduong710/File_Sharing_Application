import tkinter as tk
from tkinter import ttk
from .ui_common import Panel, guard


class SharingView(Panel):
    def __init__(self,parent,controller,on_changed):
        super().__init__(parent,controller)
        self.entry, self.on_changed = None, on_changed
        self.title=tk.StringVar(value='Select a file or folder in Browse')
        self.user, self.access=tk.StringVar(),tk.StringVar(value='read')
        ttk.Label(self,textvariable=self.title).pack(anchor='w')
        ttk.Button(self,text='Load permissions',command=self.refresh).pack(anchor='w',pady=6)
        self.tree=ttk.Treeview(self,columns=('access',),selectmode='browse')
        self.tree.heading('#0',text='User'); self.tree.heading('access',text='Permission')
        self.tree.pack(fill='both',expand=True)
        bar=ttk.Frame(self); bar.pack(fill='x',pady=8)
        ttk.Label(bar,text='User').pack(side='left')
        ttk.Entry(bar,textvariable=self.user).pack(side='left',padx=6)
        ttk.Combobox(bar,textvariable=self.access,values=('none','read','read_write','inherit'),state='readonly',width=14).pack(side='left')
        self.apply_button=ttk.Button(bar,text='Apply',command=self.apply)
        self.apply_button.pack(side='left',padx=6)
        ttk.Label(self,text='none denies access; inherit removes the explicit permission.').pack(anchor='w')
        ttk.Label(self,textvariable=self.status).pack(anchor='w')

    def set_entry(self,entry):
        self.entry=entry
        self.tree.delete(*self.tree.get_children())
        self.title.set(entry['path'] if entry else 'Select a file or folder in Browse')
        self.status.set(''); self.user.set('')
        self.apply_button.configure(state='normal' if entry and entry['access']=='owner' and entry['id'] else 'disabled')

    def refresh(self):
        e=self.entry
        if not e or not e['id']: self.status.set('Select a real resource.'); return
        def success(data):
            # Selection can change while the worker is loading this resource.
            if self.entry != e:
                return
            self.tree.delete(*self.tree.get_children())
            for g in data['grants']: self.tree.insert('','end',text=g['user'],values=(g['access'],))
            self.status.set('Your access: '+data['access'])
        self.submit(lambda conn,svc,p,c:conn.request('ACL_GET',dict(path=e['path'],**guard(e))),success)

    def apply(self):
        e=self.entry
        if not e or e['access']!='owner': self.status.set('Only the owner can change permissions.'); return
        args=dict(path=e['path'],user=self.user.get(),access=self.access.get(),**guard(e))
        def success(_): self.set_entry(None); self.on_changed()
        self.submit(lambda conn,svc,p,c:conn.request('ACL_SET',args),success)

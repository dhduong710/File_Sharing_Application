from tkinter import messagebox, simpledialog, ttk
from .errors import FspError
from .ui_common import Panel, guard


class OperationsView(Panel):
    def __init__(self, parent, controller, selected, cwd, on_changed):
        super().__init__(parent, controller)
        self.selected, self.cwd, self.on_changed = selected, cwd, on_changed
        for label, command in [('New folder',self.mkdir), ('Rename',lambda:self.mutate('RENAME')), ('Move',lambda:self.mutate('MOVE')), ('Copy',lambda:self.mutate('COPY')), ('Delete',self.delete)]:
            ttk.Button(self, text=label, command=command).pack(side='left', padx=3)
        ttk.Label(self, textvariable=self.status).pack(side='left', padx=8)

    def run(self, op, args):
        self.submit(lambda conn, svc, p, c:conn.request(op,args), lambda _:self.on_changed())

    def error(self, error):
        super().error(error)
        if isinstance(error, FspError) and error.code in ('STALE_RESOURCE', 'NOT_FOUND', 'ACCESS_DENIED'):
            # Refresh selections/permissions; never replay a rejected mutation.
            self.on_changed()

    def mkdir(self):
        if not self.ready(): return
        path = simpledialog.askstring('New folder','Destination path:', initialvalue=self.cwd().rstrip('/')+'/', parent=self)
        if path: self.run('MKDIR', {'path':path})

    def mutate(self, op):
        if not self.ready(): return
        entry = self.selected()
        if not entry or not entry['id']: self.status.set('Select a real file or folder.'); return
        dst = simpledialog.askstring(op.title(), 'Destination path (must not exist):', initialvalue=entry['path'], parent=self)
        if dst: self.run(op, dict(src=entry['path'],dst=dst,**guard(entry)))

    def delete(self):
        if not self.ready(): return
        entry = self.selected()
        if not entry or not entry['id']: self.status.set('Select a real file or folder.'); return
        if messagebox.askyesno('Delete',f'Delete {entry["path"]}'+(' and all its contents?' if entry['type']=='dir' else '?'),parent=self):
            self.run('DELETE',dict(path=entry['path'],recursive=entry['type']=='dir',**guard(entry)))

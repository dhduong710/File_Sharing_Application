"""Run the desktop client with: python3 -m client.app --port 9090."""
import argparse
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, simpledialog, ttk

from .account_view import AccountView
from .activity_view import ActivityView
from .browser import BrowserView
from .controller import AppController
from .errors import FspError
from .operations import OperationsView
from .search import SearchView
from .sharing_view import SharingView
from .transfer_view import TransferView


class WorkspaceTransferView(TransferView):
    """Refresh Duc's workspace after a rejected selection; reuse Duong's transfer UI."""
    def error(self, error):
        super().error(error)
        if isinstance(error, FspError) and error.code in ('STALE_RESOURCE', 'NOT_FOUND', 'ACCESS_DENIED'):
            self.on_changed()


class Application:
    def __init__(self,root,host='127.0.0.1',port=9090):
        self.root=root
        root.title('Group 14 · File Sharing')
        root.geometry('1100x760'); root.minsize(900,620)
        self.controller=AppController(root,host,port)
        self.account=AccountView(root,self.controller,self.logged_in,self.clear)
        self.account.pack(fill='x')
        self.tabs=ttk.Notebook(root); self.tabs.pack(fill='both',expand=True,padx=12,pady=8)
        browse_tab=ttk.Frame(self.tabs)
        self.browser=BrowserView(browse_tab,self.controller,self.selected)
        self.browser.pack(fill='both',expand=True)
        self.operations=OperationsView(browse_tab,self.controller,self.browser.selected,self.browser.cwd.get,self.changed)
        self.operations.pack(fill='x')
        toolbar=ttk.Frame(browse_tab,padding=10); toolbar.pack(fill='x')
        for label,fn in [('Upload file',lambda:self.upload(False)),('Upload folder',lambda:self.upload(True)),('Download selected',lambda:self.download(self.browser.selected()))]:
            ttk.Button(toolbar,text=label,command=fn).pack(side='left',padx=4)
        self.transfer=WorkspaceTransferView(self.tabs,self.controller,self.changed)
        self.search=SearchView(self.tabs,self.controller,self.download)
        self.sharing=SharingView(self.tabs,self.controller,self.changed)
        self.activity=ActivityView(self.tabs,self.controller)
        for widget,title in [(browse_tab,'Browse'),(self.search,'Search'),(self.sharing,'Sharing'),(self.activity,'Activity'),(self.transfer,'Transfers')]:
            self.tabs.add(widget,text=title)
        self._session=None
        self._control_state=None
        self._poll_after=None
        root.bind('<Destroy>',self.destroyed,add='+')
        root.protocol('WM_DELETE_WINDOW',self.controller.close)
        self.poll()

    def destroyed(self,event):
        if event.widget is self.root and self._poll_after is not None:
            self.root.after_cancel(self._poll_after)
            self._poll_after=None

    def selected(self,entry):
        self.sharing.set_entry(entry)

    def logged_in(self,data):
        self._session=data['session_id']
        self.clear()
        self.browser.refresh()

    def clear(self):
        self.browser.clear(); self.search.clear(); self.sharing.set_entry(None); self.activity.clear()

    def changed(self):
        self.sharing.set_entry(None); self.search.clear()
        if self.controller.session and not self.controller.is_busy(): self.browser.refresh()

    def upload(self,folder):
        if not self.transfer.ready(): return
        path=filedialog.askdirectory(parent=self.root,title='Choose folder to upload') if folder else filedialog.askopenfilename(parent=self.root,title='Choose file to upload')
        if not path: return
        local=Path(path)
        remote=simpledialog.askstring('Upload','New destination path:',initialvalue=self.browser.cwd.get().rstrip('/')+'/'+local.name,parent=self.root)
        if remote:
            self.tabs.select(self.transfer)
            (self.transfer.upload_folder if folder else self.transfer.upload_file)(local,remote)

    def download(self,entry):
        if not entry or not entry['id'] or not self.transfer.ready(): return
        path=filedialog.asksaveasfilename(title='Choose a new local '+('folder' if entry['type']=='dir' else 'file'),initialfile=entry['name'],parent=self.root,confirmoverwrite=False)
        if path:
            self.tabs.select(self.transfer)
            (self.transfer.download_folder if entry['type']=='dir' else self.transfer.download_file)(entry,Path(path))

    def poll(self):
        self._poll_after=None
        if self.controller._closing: return
        session=self.controller.session
        sid=session['session_id'] if session else None
        if sid!=self._session:
            self._session=sid
            self.clear()
            if sid and not self.controller.is_busy(): self.browser.refresh()
            elif not sid: self.account.status.set('Disconnected. Log in to continue.')
        busy=self.controller.is_busy()
        state=(bool(session),busy)
        if state!=self._control_state:
            self._control_state=state
            def buttons(widget):
                for child in widget.winfo_children():
                    if isinstance(child,ttk.Button): child.configure(state='normal' if session and not busy else 'disabled')
                    buttons(child)
            buttons(self.tabs)
            self.account.login_button.configure(state='normal' if not session and not busy else 'disabled')
            self.account.register_button.configure(state='normal' if not session and not busy else 'disabled')
            self.account.logout_button.configure(state='normal' if session and not busy else 'disabled')
        self.transfer.cancel_button.configure(state='normal' if busy and self.transfer.job_id is not None else 'disabled')
        e=self.sharing.entry
        self.sharing.apply_button.configure(state='normal' if session and not busy and e and e['access']=='owner' and e['id'] else 'disabled')
        self._poll_after=self.root.after(100,self.poll)


def main():
    parser=argparse.ArgumentParser(description='FSP/1 desktop client')
    parser.add_argument('--host',default='127.0.0.1')
    parser.add_argument('--port',type=int,default=9090)
    args=parser.parse_args()
    if not 1<=args.port<=65535: parser.error('port must be between 1 and 65535')
    root=tk.Tk(); Application(root,args.host,args.port); root.mainloop()


if __name__=='__main__': main()

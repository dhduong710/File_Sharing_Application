from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from .errors import UncertainUploadError
from .folder import load_manifest, manifest_path
from .models import FolderTransferResult
from .ui_common import Panel, guard, display_text


class TransferView(Panel):
    def __init__(self,parent,controller,on_changed):
        super().__init__(parent,controller)
        self.on_changed, self.job_id, self.retry_result, self.intent = on_changed,None,None,None
        self.detail=tk.StringVar(value='Ready')
        ttk.Label(self,textvariable=self.detail,wraplength=850).pack(anchor='w')
        self.bar=ttk.Progressbar(self,maximum=100); self.bar.pack(fill='x',pady=8)
        buttons=ttk.Frame(self); buttons.pack(fill='x')
        self.cancel_button=ttk.Button(buttons,text='Cancel',command=self.cancel)
        self.cancel_button.pack(side='left')
        ttk.Button(buttons,text='Retry folder',command=self.retry).pack(side='left',padx=6)
        ttk.Button(buttons,text='Load folder manifest',command=self.load).pack(side='left')
        ttk.Button(buttons,text='Reconcile upload',command=self.reconcile).pack(side='left',padx=6)
        self.table=ttk.Treeview(self,columns=('type','status','error'),selectmode='browse')
        self.table.heading('#0',text='Relative path'); self.table.column('#0',width=420)
        for c in ('type','status','error'): self.table.heading(c,text=c.title())
        self.table.pack(fill='both',expand=True,pady=8)
        ttk.Label(self,textvariable=self.status,wraplength=850).pack(anchor='w')

    def update_progress(self,done,total,path):
        self.bar['value']=100*done/total if total else 0
        self.detail.set(display_text(f'{path}: {done:,} / {total:,} bytes transferred'))

    def error(self,exc):
        self.job_id=None
        if isinstance(exc,UncertainUploadError):
            self.intent=exc.intent
            self.status.set('Upload outcome unknown. Log in again, then use Reconcile upload. Do not retry blindly.')
        else: super().error(exc)

    def finished(self,result):
        self.job_id=None
        if isinstance(result,FolderTransferResult):
            self.retry_result=result
            self.table.delete(*self.table.get_children())
            for item in result.items:
                self.table.insert('','end',text=display_text(item.relative_path),values=(item.type,item.status,item.error_code or ''))
            failed=sum(i.status=='failed' for i in result.items)
            complete=not result.interrupted and not failed
            self.status.set(('Folder completed' if complete else f'Folder incomplete: {failed} failed; interrupted={result.interrupted}')+f'. Manifest: {display_text(manifest_path(result))}')
            if complete: self.bar['value']=100
            self.on_changed()
        else:
            self.bar['value']=100
            self.status.set('Content verified and saved')
            self.on_changed()

    def start(self,job):
        if not self.ready(): return
        self.bar['value']=0
        self.job_id=self.submit(job,self.finished,self.update_progress)

    def upload_file(self,local:Path,remote:str):
        self.start(lambda conn,svc,p,c:svc.upload(local,remote,p,c))

    def download_file(self,entry,local:Path):
        self.start(lambda conn,svc,p,c:svc.download(entry['path'],local,p,c,guard(entry)))

    def upload_folder(self,local:Path,remote:str):
        self.start(lambda conn,svc,p,c:svc.upload_tree(local,remote,p,c))

    def download_folder(self,entry,local:Path):
        def job(conn,svc,p,c):
            conn.request('STAT',dict(path=entry['path'],**guard(entry)))
            return svc.download_tree(entry['path'],local,p,c)
        self.start(job)

    def cancel(self):
        if self.job_id is not None: self.controller.cancel(self.job_id)

    def retry(self):
        r=self.retry_result
        if r is None: self.status.set('Load a manifest or transfer a folder first.'); return
        self.start(lambda conn,svc,p,c:svc.upload_tree(r.local_root,r.remote_root,p,c,r) if r.direction=='upload' else svc.download_tree(r.remote_root,r.local_root,p,c,r))

    def load(self):
        if self.controller.is_busy(): return
        path=filedialog.askopenfilename(title='Open folder manifest',filetypes=[('JSON manifest','*.json')],parent=self)
        if path:
            try:
                self.retry_result=load_manifest(Path(path))
                self.status.set('Manifest loaded. Log in to the original account and use Retry folder.')
            except Exception as exc: self.error(exc)

    def reconcile(self):
        intent=self.intent
        if intent is None: self.status.set('No uncertain upload to reconcile.'); return
        def success(result):
            self.intent=None
            self.finished(result)
            self.status.set('Matching content found by STAT. This confirms content, not the identity of the original request.')
        self.submit(lambda conn,svc,p,c:svc.reconcile_upload(intent),success)

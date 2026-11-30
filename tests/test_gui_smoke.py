"""Actual Tk panels + two independent controllers + real C server (Xvfb)."""
import gc
import os
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from client.app import Application
from client.transfer import TransferService
from support import RunningServer


@unittest.skipUnless(os.environ.get('DISPLAY'), 'GUI requires DISPLAY; run make gui-test with Xvfb')
class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        self.server=RunningServer().__enter__()
        self.temp=tempfile.TemporaryDirectory(prefix='fsp-gui-')
        self.path=Path(self.temp.name)
        self.root=tk.Tk()
        self.callbacks=[]
        self.root.report_callback_exception=lambda *exc:self.callbacks.append(exc)
        self.alice=Application(self.root,'127.0.0.1',self.server.port)
        self.other=tk.Toplevel(self.root)
        self.bob=Application(self.other,'127.0.0.1',self.server.port)

    def pump(self,predicate,timeout=12):
        deadline=time.monotonic()+timeout
        while not predicate():
            self.root.update()
            if self.callbacks: self.fail(str(self.callbacks))
            if time.monotonic()>deadline: self.fail('Tk workflow timed out')
            time.sleep(.01)
        self.root.update()
        self.assertFalse(self.callbacks)

    def idle(self,app): self.pump(lambda:not app.controller.is_busy())

    def tearDown(self):
        for app in (self.bob,self.alice):
            if not app.controller._closing: app.controller.close()
        deadline=time.monotonic()+5
        while not all(a.controller._closed for a in (self.alice,self.bob)) and time.monotonic()<deadline:
            try: self.root.update()
            except tk.TclError: break
            time.sleep(.01)
        self.assertTrue(all(a.controller._closed for a in (self.alice,self.bob)))
        # Dispose old Tk objects on their creating thread before the next test
        # starts new network workers which can otherwise trigger cyclic GC.
        self.alice=self.bob=self.root=self.other=None
        del app
        gc.collect()
        self.server.__exit__(None,None,None)
        self.temp.cleanup()

    def login(self,app,name):
        app.account.username.set(name); app.account.password.set('gui-password')
        app.account.register(); self.idle(app)
        self.assertIn('created',app.account.status.get())
        app.account.password.set('gui-password'); app.account.login(); self.idle(app)
        self.assertEqual(app.controller.session['username'],name)
        self.assertEqual(app.account.password.get(),'')

    def select(self,app,name):
        iid=next(i for i,e in app.browser.entries.items() if e['name']==name)
        app.browser.tree.selection_set(iid); self.root.update()
        return app.browser.selected()

    def test_two_gui_clients_full_workflow_and_cancel_disconnect(self):
        self.login(self.alice,'alice'); self.login(self.bob,'bob')
        self.assertEqual(len(self.alice.tabs.tabs()),5)
        source=self.path/'hello.txt'; source.write_bytes(b'GUI real file\x00\xff')
        self.alice.transfer.upload_file(source,'/hello.txt'); self.idle(self.alice)
        self.assertIn('verified',self.alice.transfer.status.get())
        self.bob.search.query.set('hello'); self.bob.search.search(); self.idle(self.bob)
        self.assertEqual(len(self.bob.search.entries),0)
        entry=self.select(self.alice,'hello.txt')
        self.alice.sharing.refresh(); self.idle(self.alice)
        self.assertIn('owner',self.alice.sharing.status.get())
        self.alice.sharing.user.set('bob'); self.alice.sharing.access.set('read'); self.alice.sharing.apply(); self.idle(self.alice)
        self.select(self.alice,'hello.txt')
        self.alice.sharing.refresh()
        self.alice.sharing.set_entry(None)
        self.idle(self.alice)
        self.assertFalse(self.alice.sharing.tree.get_children())
        self.bob.search.query.set('hello'); self.bob.search.search(); self.idle(self.bob)
        self.assertEqual(len(self.bob.search.entries),1)
        self.bob.search.tree.selection_set('0')
        target=self.path/'download.txt'
        with patch('client.app.filedialog.asksaveasfilename',return_value=str(target)):
            self.bob.search.download()
        self.idle(self.bob)
        self.assertEqual(target.read_bytes(),source.read_bytes())
        self.alice.activity.refresh(); self.idle(self.alice)
        self.assertTrue(self.alice.activity.tree.get_children())
        # Exercise operation dialogs while retaining the real worker/handler.
        self.select(self.alice,'hello.txt')
        with patch('client.operations.simpledialog.askstring',return_value='/renamed.txt'):
            self.alice.operations.mutate('RENAME')
        self.idle(self.alice)
        self.assertIn('renamed.txt',[e['name'] for e in self.alice.browser.entries.values()])
        # Slow only progress production to make the cancellation point deterministic.
        big=self.path/'big'
        with big.open('wb') as f: f.truncate(8*1024*1024)
        upload=TransferService.upload
        def paced(service,local,remote,progress,cancel):
            def report(*args): progress(*args); time.sleep(.005)
            return upload(service,local,remote,report,cancel)
        with patch.object(TransferService,'upload',paced):
            self.alice.transfer.upload_file(big,'/cancelled')
            self.pump(lambda:self.alice.transfer.bar['value']>0)
            self.assertTrue(self.alice.controller.is_busy())
            self.alice.transfer.cancel()
            self.idle(self.alice)
        self.pump(lambda:self.alice.controller.session is None and not self.alice.browser.entries)
        self.assertIsNone(self.alice.sharing.entry)
        self.assertFalse(self.alice.search.entries)
        self.assertFalse(self.alice.controller._conn.connected)
        self.assertTrue(self.bob.controller.session)
        self.bob.account.logout(); self.idle(self.bob)
        self.assertIsNone(self.bob.controller.session)
        self.assertFalse(self.bob.browser.entries)

    def test_s20_close_window_during_real_transfer_drains_worker(self):
        self.login(self.alice,'alice'); self.login(self.bob,'bob')
        source=self.path/'large'
        with source.open('wb') as f: f.truncate(8*1024*1024)
        upload=TransferService.upload
        def paced(service,local,remote,progress,cancel):
            def report(*args): progress(*args); time.sleep(.01)
            return upload(service,local,remote,report,cancel)
        with patch.object(TransferService,'upload',paced):
            self.bob.transfer.upload_file(source,'/closing')
            self.pump(lambda:self.bob.transfer.bar['value']>0)
            before=self.bob.transfer.status.get()
            self.bob.controller.close()
            self.pump(lambda:not self.bob.controller._worker.is_alive())
        self.assertFalse(self.bob.controller._conn.connected)
        self.alice.browser.refresh(); self.idle(self.alice)
        self.assertTrue(self.alice.controller.session)
        conn=self.server.connection()
        try:
            conn.request('LOGIN',dict(username='bob',password='gui-password'))
            from client.errors import FspError
            with self.assertRaises(FspError) as error: conn.request('STAT',dict(path='/closing'))
            self.assertEqual(error.exception.code,'NOT_FOUND')
        finally: conn.close()
        self.assertNotIn('verified',before.lower())
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])

    def test_s26_gui_reports_unrepresentable_local_filename(self):
        self.login(self.alice,'alice')
        source=self.path/'names'; source.mkdir(); (source/'valid.txt').write_text('Xin chào')
        fd=os.open(os.fsencode(source)+b'/bad-\xff',os.O_WRONLY|os.O_CREAT,0o600); os.close(fd)
        self.alice.transfer.upload_folder(source,'/names'); self.idle(self.alice)
        self.assertIn('incomplete',self.alice.transfer.status.get().lower())
        self.assertTrue(self.alice.controller.session)
        values=[self.alice.transfer.table.item(i) for i in self.alice.transfer.table.get_children()]
        self.assertEqual(sum('failed' in item['values'] for item in values),1)

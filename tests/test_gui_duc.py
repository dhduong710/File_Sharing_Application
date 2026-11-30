"""Duc's Tk regression tests using existing real-server/two-window fixtures."""
import os
import unittest
from unittest.mock import patch
from tkinter import ttk

import test_gui_smoke as baseline


@unittest.skipUnless(os.environ.get('DISPLAY'), 'Run under Xvfb or WSLg')
class DucGuiTests(unittest.TestCase):
    setUp = baseline.GuiSmokeTests.setUp
    tearDown = baseline.GuiSmokeTests.tearDown
    pump = baseline.GuiSmokeTests.pump
    idle = baseline.GuiSmokeTests.idle
    login = baseline.GuiSmokeTests.login
    select = baseline.GuiSmokeTests.select

    def request(self, app, op, args):
        result, errors = [], []
        app.controller.submit(lambda conn, svc, p, c: conn.request(op, args), result.append, errors.append)
        self.idle(app)
        self.assertEqual(errors, [])
        return result[0]

    def address_entry(self):
        bar = self.alice.browser.winfo_children()[0]
        return next(widget for widget in bar.winfo_children() if isinstance(widget, ttk.Entry))

    def test_unsubmitted_address_does_not_change_cwd_or_mkdir_destination(self):
        self.login(self.alice, 'alice')
        self.request(self.alice, 'MKDIR', dict(path='/docs'))
        self.alice.browser.navigate('/docs'); self.idle(self.alice)
        field = self.address_entry()
        field.delete(0, 'end'); field.insert(0, '/not-visited')
        self.assertEqual(self.alice.browser.cwd.get(), '/docs')
        with patch('client.operations.simpledialog.askstring', return_value='/docs/new') as dialog:
            self.alice.operations.mkdir()
            self.assertEqual(dialog.call_args.kwargs['initialvalue'], '/docs/')
        self.idle(self.alice)
        self.assertEqual([e['name'] for e in self.alice.browser.entries.values()], ['new'])
        self.alice.browser.navigate('/missing'); self.idle(self.alice)
        self.assertEqual(self.alice.browser.cwd.get(), '/docs')
        self.assertEqual(field.get(), '/docs')
        self.assertIn('NOT_FOUND', self.alice.browser.status.get())

    def test_failed_search_discards_previous_results_and_can_retry(self):
        self.login(self.alice, 'alice')
        source = self.path/'match.txt'; source.write_text('hello')
        self.alice.transfer.upload_file(source, '/match.txt'); self.idle(self.alice)
        self.alice.search.query.set('match'); self.alice.search.search(); self.idle(self.alice)
        self.assertEqual(len(self.alice.search.entries), 1)
        self.alice.search.query.set(''); self.alice.search.search(); self.idle(self.alice)
        self.assertFalse(self.alice.search.entries)
        self.assertFalse(self.alice.search.tree.get_children())
        self.assertTrue(self.alice.controller.session)
        self.alice.search.query.set('match'); self.alice.search.search(); self.idle(self.alice)
        self.assertEqual(len(self.alice.search.entries), 1)

    def test_stale_delete_refreshes_selection_without_replaying_mutation(self):
        self.login(self.alice, 'alice'); self.login(self.bob, 'bob')
        folder = self.request(self.alice, 'MKDIR', dict(path='/docs'))['entry']
        source = self.path/'file'; source.write_text('keep')
        self.alice.transfer.upload_file(source, '/docs/file'); self.idle(self.alice)
        self.request(self.alice, 'ACL_SET', dict(path='/docs', user='bob', access='read_write'))
        self.alice.browser.navigate('/docs'); self.idle(self.alice)
        selected = self.select(self.alice, 'file')
        alias = f'/shared/alice/{folder["id"]}'
        self.request(self.bob, 'RENAME', dict(src=alias+'/file', dst=alias+'/renamed'))
        self.request(self.bob, 'RENAME', dict(src=alias+'/renamed', dst=alias+'/file'))
        with patch('client.operations.messagebox.askyesno', return_value=True):
            self.alice.operations.delete()
        self.idle(self.alice)
        fresh = next(e for e in self.alice.browser.entries.values() if e['name'] == 'file')
        self.assertGreater(fresh['version'], selected['version'])
        self.assertEqual(fresh['id'], selected['id'])
        self.assertIsNone(self.alice.browser.selected())
        self.assertIsNone(self.alice.sharing.entry)
        self.assertIn('STALE_RESOURCE', self.alice.operations.status.get())

    def test_directory_dialogs_create_rename_copy_move_delete(self):
        self.login(self.alice, 'alice')
        with patch('client.operations.simpledialog.askstring', return_value='/tree'):
            self.alice.operations.mkdir()
        self.idle(self.alice)
        self.request(self.alice, 'MKDIR', dict(path='/tree/empty'))
        source = self.path/'file'; source.write_bytes(b'content\x00')
        self.alice.transfer.upload_file(source, '/tree/file'); self.idle(self.alice)
        for name, op, dst in [('tree', 'RENAME', '/renamed'), ('renamed', 'COPY', '/copy'),
                              ('copy', 'MOVE', '/renamed/moved')]:
            self.select(self.alice, name)
            with patch('client.operations.simpledialog.askstring', return_value=dst):
                self.alice.operations.mutate(op)
            self.idle(self.alice)
            self.assertEqual(self.alice.operations.status.get(), 'Done')
        self.select(self.alice, 'renamed')
        with patch('client.operations.messagebox.askyesno', return_value=True):
            self.alice.operations.delete()
        self.idle(self.alice)
        self.assertEqual([e['name'] for e in self.alice.browser.entries.values()], ['shared'])
        self.assertEqual(list((self.server.data_dir/'blobs').iterdir()), [])

    def test_stale_search_download_clears_results_and_keeps_destination_absent(self):
        self.login(self.alice, 'alice'); self.login(self.bob, 'bob')
        source = self.path/'file.txt'; source.write_text('keep')
        self.alice.transfer.upload_file(source, '/file.txt'); self.idle(self.alice)
        self.alice.search.query.set('file'); self.alice.search.search(); self.idle(self.alice)
        self.alice.search.tree.selection_set('0')
        # A real ACL update changes the selected file's version, while the
        # search panel still holds its earlier Entry snapshot.
        self.request(self.alice, 'ACL_SET', dict(path='/file.txt', user='bob', access='read'))
        destination = self.path/'download.txt'
        with patch('client.app.filedialog.asksaveasfilename', return_value=str(destination)):
            self.alice.search.download()
        self.idle(self.alice)
        self.assertIn('STALE_RESOURCE', self.alice.transfer.status.get())
        self.assertFalse(self.alice.search.entries)
        self.assertFalse(destination.exists())
        self.assertFalse(list(self.path.glob('*.part')))
        self.assertTrue(self.alice.controller.session)

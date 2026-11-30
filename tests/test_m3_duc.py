"""Duc's M3: invalid storage objects and deterministic namespace/ACL races.

Reuse the existing fault shim unchanged; all operations use real C providers.
"""
import errno
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest

from client.errors import FspError
from support import ROOT, request
import test_hardening as baseline


class DucM3StorageProviderTests(unittest.TestCase):
    def test_fifo_staging_rejected_without_blocking_or_publication(self):
        with tempfile.TemporaryDirectory(prefix='fsp-duc-m3-provider-') as temporary:
            root = Path(temporary)
            peer = root/'provider'
            sources = sorted(str(p) for p in (ROOT/'server/src').glob('*.c') if p.name != 'main.c')
            compiled = subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + [
                '-std=c11', '-D_POSIX_C_SOURCE=200809L', '-D_FILE_OFFSET_BITS=64',
                '-Wall', '-Wextra', '-Werror', '-pthread',
                '-I'+str(ROOT/'server/include'), '-I'+str(ROOT/'server/src'),
                '-I'+str(ROOT/'build'), str(ROOT/'tests/fixtures/duc_m3_storage.c'),
                *sources, '-o', str(peer), '-lsqlite3', '-lcrypto', '-lcjson', '-pthread',
            ], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            result = subprocess.run([str(peer), str(root/'data')],
                                    capture_output=True, text=True, timeout=3)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list((root/'data/blobs').iterdir()), [])
            self.assertEqual(list((root/'data/staging').iterdir()), [])


class DucM3ResourceTests(unittest.TestCase):
    # Borrow fixture helpers, not the baseline TestCase (which would repeat its tests).
    setUp = baseline.HardeningTests.setUp
    tearDown = baseline.HardeningTests.tearDown
    account = baseline.HardeningTests.account
    upload = baseline.HardeningTests.upload
    arm = baseline.HardeningTests.arm
    hit = baseline.HardeningTests.hit
    error = baseline.HardeningTests.error
    clean = baseline.HardeningTests.clean

    def blob_path(self):
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            name, = db.execute("SELECT blob_id FROM resources WHERE type='file'").fetchone()
        return self.server.data_dir/'blobs'/name

    def test_s12_s23_invalid_committed_blob_fails_closed_on_restart(self):
        self.upload('/file', b'original')
        blob = self.blob_path()
        self.conn.close()
        self.server.stop()
        original = blob.read_bytes()
        outside = self.root/'outside'
        outside.write_bytes(original)
        for kind in ('fifo', 'symlink', 'directory', 'wrong_size'):
            with self.subTest(kind=kind):
                blob.unlink()
                if kind == 'fifo':
                    os.mkfifo(blob, 0o600)
                elif kind == 'symlink':
                    blob.symlink_to(outside)
                elif kind == 'directory':
                    blob.mkdir()
                else:
                    blob.write_bytes(b'truncated')
                try:
                    result = subprocess.run([
                        str(ROOT/'build/fsp_server'), '--port', '0',
                        '--data-dir', str(self.server.data_dir),
                    ], capture_output=True, text=True, timeout=3)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('READY', result.stdout)
                    self.assertIn('IO_ERROR', result.stderr)
                    self.assertEqual(outside.read_bytes(), original)
                finally:
                    if kind == 'directory':
                        blob.rmdir()
                    else:
                        blob.unlink()
                    blob.write_bytes(original)
        self.server.start()
        conn = self.server.connection()
        self.connections.append(conn)
        conn.request('LOGIN', dict(username='alice', password=baseline.PW))
        self.assertEqual(conn.request('STAT', dict(path='/file'))['entry']['size'], len(original))
        self.clean()

    def test_s12_fifo_blob_read_returns_error_and_releases_namespace(self):
        entry = self.upload('/file', b'original').entry
        bob = self.account('bob')
        bob.request('LOGOUT', {})
        self.conn.request('ACL_SET', dict(path='/file', user='bob', access='read'))
        alias = f'/shared/alice/{entry["id"]}'
        blob = self.blob_path()
        original = blob.read_bytes()
        blob.unlink()
        os.mkfifo(blob, 0o600)
        try:
            for op, args in [('DOWNLOAD_INIT', dict(path=alias)),
                             ('COPY', dict(src=alias, dst='/copy'))]:
                with self.subTest(op=op), self.server.raw() as raw:
                    try:
                        self.assertEqual(request(raw, 1, 'LOGIN', dict(username='bob', password=baseline.PW))['status'], 'OK')
                        self.assertEqual(request(raw, 2, op, args)['code'], 'IO_ERROR')
                        self.assertEqual(request(raw, 3, 'PING', {})['status'], 'OK')
                        request(raw, 4, 'LOGOUT', {})
                    finally:
                        # Unstick the pre-fix reader on regression failure so teardown can drain.
                        try:
                            writer = os.open(blob, os.O_WRONLY | os.O_NONBLOCK)
                        except OSError as exc:
                            if exc.errno != errno.ENXIO:
                                raise
                        else:
                            os.close(writer)
            self.conn.request('MKDIR', dict(path='/still-responsive'))
        finally:
            blob.unlink()
            blob.write_bytes(original)
        self.clean()

    def copy_while_acl_changes(self, change):
        self.conn.request('MKDIR', dict(path='/tree'))
        entry = self.upload('/tree/file', b'x'*65537).entry
        folder = self.conn.request('STAT', dict(path='/tree'))['entry']
        target = self.conn.request('MKDIR', dict(path='/target'))['entry']
        bob = self.account('bob')
        bob.request('LOGOUT', {})
        self.conn.request('ACL_SET', dict(path='/tree', user='bob', access='read'))
        self.conn.request('ACL_SET', dict(path='/target', user='bob', access='read_write'))
        src, dst = f'/shared/alice/{folder["id"]}', f'/shared/alice/{target["id"]}/copy'
        result, errors = [], []
        self.arm('stage_written', 'pause')

        def copy():
            conn = self.server.connection()
            try:
                conn.request('LOGIN', dict(username='bob', password=baseline.PW))
                try:
                    conn.request('COPY', dict(src=src, dst=dst))
                    result.append('OK')
                except FspError as exc:
                    result.append(exc.code)
                self.assertEqual(conn.request('PING', {}), {})
            except Exception as exc:
                errors.append(exc)
            finally:
                conn.close()

        worker = threading.Thread(target=copy)
        worker.start()
        try:
            deadline = time.monotonic()+5
            while not self.control.with_suffix('.seen').exists() and time.monotonic() < deadline:
                time.sleep(.01)
            self.hit('stage_written')
            # Metadata operations must progress while COPY is paused outside the namespace lock.
            self.assertEqual(self.conn.request('PWD', {})['cwd'], '/')
            self.error('TRANSFER_CONFLICT', self.conn, 'RENAME', dict(src='/tree', dst='/renamed'))
            path, access = {'source': ('/tree/file', 'none'),
                            'destination': ('/target', 'read'),
                            'version': ('/tree/file', 'read_write')}[change]
            self.conn.request('ACL_SET', dict(path=path, user='bob', access=access))
        finally:
            self.control.with_suffix('.resume').touch()
            worker.join(10)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(result, ['STALE_RESOURCE' if change == 'version' else 'ACCESS_DENIED'])
        self.error('NOT_FOUND', self.conn, 'STAT', dict(path='/target/copy'))
        self.assertEqual(self.conn.request('STAT', dict(path='/tree/file'))['entry']['id'], entry['id'])
        self.clean()
        # Both source and destination reservations must be released after rollback.
        self.conn.request('RENAME', dict(src='/tree', dst='/renamed'))
        self.conn.request('MKDIR', dict(path='/target/after-failure'))

    def test_s11_s19_copy_rechecks_descendant_access_during_io(self):
        self.copy_while_acl_changes('source')

    def test_s11_s19_copy_rechecks_destination_access_before_commit(self):
        self.copy_while_acl_changes('destination')

    def test_s18_s19_copy_rechecks_descendant_version_before_commit(self):
        self.copy_while_acl_changes('version')

    def test_s08_simultaneous_mkdir_has_one_winner(self):
        folder = self.conn.request('MKDIR', dict(path='/parent'))['entry']
        for user in ('bob', 'carol'):
            conn = self.account(user)
            conn.request('LOGOUT', {})
            self.conn.request('ACL_SET', dict(path='/parent', user=user, access='read_write'))
        barrier = threading.Barrier(2)
        results, errors = [], []

        def create(user):
            conn = self.server.connection()
            try:
                conn.request('LOGIN', dict(username=user, password=baseline.PW))
                barrier.wait(timeout=5)
                try:
                    conn.request('MKDIR', dict(path=f'/shared/alice/{folder["id"]}/same'))
                    results.append('OK')
                except FspError as exc:
                    results.append(exc.code)
            except Exception as exc:
                errors.append(exc)
            finally:
                conn.close()

        workers = [threading.Thread(target=create, args=(user,)) for user in ('bob', 'carol')]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(10)
            self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertCountEqual(results, ['OK', 'ALREADY_EXISTS'])
        self.assertEqual([e['name'] for e in self.conn.request('LIST', dict(path='/parent'))['entries']], ['same'])
        self.clean()

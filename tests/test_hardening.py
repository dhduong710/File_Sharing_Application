"""M3 deterministic OS/SQLite boundary faults and real multi-client acceptance.

LD_PRELOAD is set only for disposable test servers; production has no hooks.
"""
import errno
import hashlib
import os
from pathlib import Path
import select
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from client.errors import FspError, LocalFileError, TransportError, UncertainUploadError
from client.folder import load_manifest, manifest_path
from client.models import UploadIntent
from client.transfer import TransferService
from support import ROOT, RunningServer, request

PW='hardening-password'
EMPTY=hashlib.sha256(b'').hexdigest()
QUIET=lambda *args:None


class HardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='fsp-m3-')
        self.root=Path(self.temp.name); self.control=self.root/'fault'
        self.server=RunningServer(self.root/'data',env={'LD_PRELOAD':str(ROOT/'build/io_faults.so'),'FSP_TEST_CONTROL':str(self.control)}).__enter__()
        self.connections=[]
        self.conn=self.account('alice'); self.svc=TransferService(self.conn); self.cancel=threading.Event()

    def tearDown(self):
        for conn in self.connections: conn.close()
        try: self.server.__exit__(None,None,None)
        finally: self.temp.cleanup()

    def account(self,user):
        conn=self.server.connection(); self.connections.append(conn)
        conn.request('REGISTER',dict(username=user,password=PW))
        conn.request('LOGIN',dict(username=user,password=PW)); return conn

    def reconnect(self,user='alice',conn=None):
        conn=conn or self.conn; conn.close(); conn.connect('127.0.0.1',self.server.port)
        until=time.monotonic()+4
        while True:
            try: return conn.request('LOGIN',dict(username=user,password=PW))
            except FspError as e:
                if e.code!='ALREADY_LOGGED_IN' or time.monotonic()>until: raise
                time.sleep(.01)

    def arm(self,point,action):
        self.control.with_suffix('.seen').unlink(missing_ok=True)
        self.control.with_suffix('.resume').unlink(missing_ok=True)
        self.control.write_text(point+' '+action)

    def hit(self,point):
        self.assertEqual(self.control.with_suffix('.seen').read_text(),point)

    def error(self,code,conn,op,args):
        with self.assertRaises(FspError) as caught: conn.request(op,args)
        self.assertEqual(caught.exception.code,code)

    def upload(self,path='/file',data=b'content'*20000,svc=None):
        source=self.root/'source'; source.write_bytes(data)
        return (svc or self.svc).upload(source,path,QUIET,self.cancel)

    def clean(self):
        until=time.monotonic()+4
        while list((self.server.data_dir/'staging').iterdir()) and time.monotonic()<until: time.sleep(.01)
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(),[])
            expected={row[0] for row in db.execute('SELECT blob_id FROM resources WHERE blob_id IS NOT NULL')}
        self.assertEqual({p.name for p in (self.server.data_dir/'blobs').iterdir()},expected)

    def test_s02_disconnect_upload_releases_session_and_reservation(self):
        ready=self.conn.request('UPLOAD_INIT',dict(path='/incomplete',size=65537,sha256='0'*64))
        self.conn.send_data(ready['transfer_id'],0,b'x'*65536); self.conn.close()
        self.reconnect()
        self.error('NOT_FOUND',self.conn,'STAT',dict(path='/incomplete'))
        self.upload('/incomplete',b'restarted at zero'); self.clean()

    def test_s04_all_reconciliation_outcomes(self):
        with self.assertRaises(FspError) as exc: self.svc.reconcile_upload(UploadIntent('/absent',0,EMPTY))
        self.assertEqual(exc.exception.code,'NOT_FOUND')
        result=self.upload('/exists',b'actual')
        self.assertTrue(self.svc.reconcile_upload(UploadIntent('/exists',6,result.sha256)).reconciled)
        with self.assertRaises(FspError) as exc: self.svc.reconcile_upload(UploadIntent('/exists',0,EMPTY))
        self.assertEqual(exc.exception.code,'ALREADY_EXISTS')

    def test_s06_other_user_list_while_large_upload_waits_for_data(self):
        bob=self.account('bob'); ready=self.conn.request('UPLOAD_INIT',dict(path='/large',size=100*1024*1024,sha256='0'*64))
        self.conn.send_data(ready['transfer_id'],0,b'x'*65536)
        start=time.monotonic(); self.assertEqual(bob.request('PWD',{})['cwd'],'/')
        bob.request('LIST',dict(path='/')); self.assertLess(time.monotonic()-start,2)
        self.conn.request('TRANSFER_ABORT',dict(transfer_id=ready['transfer_id'])); self.clean()

    def test_s08_simultaneous_same_name_one_winner(self):
        folder=self.conn.request('MKDIR',dict(path='/shared_folder'))['entry']
        for user in ('bob','carol'):
            c=self.account(user); c.request('LOGOUT',{})
            self.conn.request('ACL_SET',dict(path='/shared_folder',user=user,access='read_write'))
        barrier=threading.Barrier(2); results=[]; errors=[]
        def contender(user):
            c=self.server.connection()
            try:
                c.request('LOGIN',dict(username=user,password=PW)); barrier.wait(timeout=5)
                try:
                    ready=c.request('UPLOAD_INIT',dict(path=f'/shared/alice/{folder["id"]}/same',size=0,sha256=EMPTY))
                    c.request('UPLOAD_COMMIT',dict(transfer_id=ready['transfer_id'])); results.append('OK')
                except FspError as exc: results.append(exc.code)
            except Exception as exc: errors.append(exc)
            finally: c.close()
        threads=[threading.Thread(target=contender,args=(u,)) for u in ('bob','carol')]
        for t in threads: t.start()
        for t in threads: t.join(10); self.assertFalse(t.is_alive())
        self.assertEqual(errors,[]); self.assertEqual(results.count('OK'),1)
        self.assertTrue(set(results)<= {'OK','ALREADY_EXISTS','TRANSFER_CONFLICT'})
        self.assertEqual(len(self.conn.request('LIST',dict(path='/shared_folder'))['entries']),1); self.clean()

    def test_s09_download_pin_blocks_file_and_ancestor_mutations(self):
        bob=self.account('bob'); self.conn.request('MKDIR',dict(path='/tree'))
        file=self.upload('/tree/file',b'x'*(8*1024*1024))
        self.conn.request('ACL_SET',dict(path='/tree/file',user='bob',access='read'))
        bob.request('DOWNLOAD_INIT',dict(path=f'/shared/alice/{file.entry["id"]}'))
        for op,args in [('DELETE',dict(path='/tree',recursive=True)),('RENAME',dict(src='/tree/file',dst='/tree/renamed')),('MOVE',dict(src='/tree',dst='/moved'))]:
            self.error('TRANSFER_CONFLICT',self.conn,op,args)
        bob.close()
        deadline=time.monotonic()+4
        while True:
            try: self.conn.request('RENAME',dict(src='/tree',dst='/moved')); break
            except FspError as e:
                if e.code!='TRANSFER_CONFLICT' or time.monotonic()>deadline: raise
                time.sleep(.01)
        self.clean()

    def test_s11_read_only_cannot_modify_any_way(self):
        bob=self.account('bob'); folder=self.conn.request('MKDIR',dict(path='/tree'))['entry']; self.upload('/tree/file',b'x')
        self.conn.request('ACL_SET',dict(path='/tree',user='bob',access='read'))
        base=f'/shared/alice/{folder["id"]}'
        for op,args in [('MKDIR',dict(path=base+'/new')),('UPLOAD_INIT',dict(path=base+'/new',size=0,sha256=EMPTY)),('DELETE',dict(path=base+'/file',recursive=False)),('RENAME',dict(src=base+'/file',dst=base+'/renamed')),('MOVE',dict(src=base+'/file',dst='/mine'))]:
            self.error('ACCESS_DENIED',bob,op,args)
        TransferService(bob).download(base+'/file',self.root/'readable',QUIET,self.cancel)

    def test_s14_actual_permission_denial_and_local_disk_failure(self):
        stage=self.server.data_dir/'staging'; stage.chmod(0o500)
        try: self.error('IO_ERROR',self.conn,'UPLOAD_INIT',dict(path='/blocked',size=0,sha256=EMPTY))
        finally: stage.chmod(0o700)
        self.upload('/blocked',b'valid')
        with patch('client.local.write_all',side_effect=OSError(errno.ENOSPC,'test disk full')):
            with self.assertRaises(LocalFileError): self.svc.download('/blocked',self.root/'no-space',QUIET,self.cancel)
        self.assertFalse((self.root/'no-space').exists()); self.assertFalse(list(self.root.glob('*.part')))
        self.reconnect(); self.clean()

    def test_s14_server_write_sync_link_and_commit_errors_cleanup(self):
        for point,action in [('stage_write','ENOSPC'),('stage_sync','ENOSPC'),('blob_link','EACCES'),('blob_sync','ENOSPC'),('commit_before','ENOSPC')]:
            with self.subTest(point=point):
                ready=self.conn.request('UPLOAD_INIT',dict(path='/faulted',size=1,sha256=hashlib.sha256(b'x').hexdigest()))
                self.arm(point,action)
                if point=='stage_write':
                    self.conn.send_data(ready['transfer_id'],0,b'x')
                    with self.assertRaises(TransportError): self.conn.recv_frame()
                    self.reconnect()
                else:
                    self.conn.send_data(ready['transfer_id'],0,b'x')
                    self.error('NO_SPACE' if action=='ENOSPC' else 'IO_ERROR',self.conn,'UPLOAD_COMMIT',dict(transfer_id=ready['transfer_id']))
                self.hit(point); self.error('NOT_FOUND',self.conn,'STAT',dict(path='/faulted'))
                self.clean()
                self.upload('/faulted',b'retry'); self.conn.request('DELETE',dict(path='/faulted',recursive=False))

    def test_s17_interrupted_folder_reconnect_retry_retains_completed(self):
        source=self.root/'folder'; source.mkdir(); (source/'a').write_bytes(b'a'); (source/'b').write_bytes(b'b'*65537); (source/'empty').mkdir()
        def stop_on_b(done,total,path):
            if path.endswith('/b'): self.conn.close()
        first=self.svc.upload_tree(source,'/folder',stop_on_b,self.cancel)
        self.assertTrue(first.interrupted); self.assertEqual(first,load_manifest(manifest_path(first)))
        self.assertEqual(next(i for i in first.items if i.relative_path=='a').status,'completed')
        self.reconnect(); second=self.svc.upload_tree(source,'/folder',QUIET,self.cancel,first)
        self.assertFalse(second.interrupted); self.assertTrue(all(i.status!='failed' for i in second.items))
        self.assertEqual(next(i for i in second.items if i.relative_path=='a').status,'skipped'); self.clean()

    def test_s18_stale_search_selection_revalidated_at_download(self):
        original=self.upload('/selected',b'old')
        hit=self.conn.request('SEARCH',dict(query='selected',base_path='/'))['entries'][0]
        self.conn.request('DELETE',dict(path='/selected',recursive=False)); self.upload('/selected',b'new')
        self.error('STALE_RESOURCE',self.conn,'DOWNLOAD_INIT',dict(path=hit['path'],expected_id=hit['id'],expected_version=hit['version']))
        self.assertEqual(original.entry['id'],hit['id'])
        bob=self.account('bob'); self.conn.request('ACL_SET',dict(path='/selected',user='bob',access='read'))
        hit=bob.request('SEARCH',dict(query='selected',base_path='/'))['entries'][0]
        self.conn.request('ACL_SET',dict(path='/selected',user='bob',access='none'))
        self.error('NOT_FOUND',bob,'DOWNLOAD_INIT',dict(path=hit['path'],expected_id=hit['id'],expected_version=hit['version']))

    def test_s22_destination_created_after_init_is_not_overwritten(self):
        self.upload('/file',b'x'*65537); target=self.root/'collision'
        def race(*_):
            if not target.exists(): target.write_bytes(b'keep me')
        with self.assertRaises(LocalFileError): self.svc.download('/file',target,race,self.cancel)
        self.assertEqual(target.read_bytes(),b'keep me'); self.assertFalse(list(self.root.glob('*.part')))

    def test_s23_crash_at_each_upload_publication_boundary(self):
        for point in ('stage_written','stage_synced','blob_linked','blob_synced','insert_after','commit_before','commit_after'):
            with self.subTest(point=point):
                ready=self.conn.request('UPLOAD_INIT',dict(path='/crash',size=1,sha256=hashlib.sha256(b'x').hexdigest()))
                self.arm(point,'crash'); self.conn.send_data(ready['transfer_id'],0,b'x')
                with self.assertRaises(TransportError):
                    if point=='stage_written': self.conn.recv_frame()
                    else: self.conn.request('UPLOAD_COMMIT',dict(transfer_id=ready['transfer_id']))
                self.server.expect_crash(); self.hit(point); self.server.start(); self.reconnect()
                if point=='commit_after':
                    self.assertEqual(self.conn.request('STAT',dict(path='/crash'))['sha256'],hashlib.sha256(b'x').hexdigest())
                    self.svc.download('/crash',self.root/'survived',QUIET,self.cancel)
                    self.conn.request('DELETE',dict(path='/crash',recursive=False))
                else: self.error('NOT_FOUND',self.conn,'STAT',dict(path='/crash'))
                self.clean()

    def test_s23_copy_crash_is_whole_tree_or_absent(self):
        self.conn.request('MKDIR',dict(path='/source')); self.conn.request('MKDIR',dict(path='/source/empty'))
        self.upload('/source/a',b'a'*65537); self.upload('/source/b',b'b')
        for point in ('stage_written','blob_linked','insert_after','commit_before','commit_after'):
            with self.subTest(point=point):
                self.arm(point,'crash')
                with self.assertRaises(TransportError): self.conn.request('COPY',dict(src='/source',dst='/copy'))
                self.server.expect_crash(); self.hit(point); self.server.start(); self.reconnect()
                if point=='commit_after':
                    self.assertEqual(len(self.conn.request('LIST',dict(path='/copy'))['entries']),3)
                    self.assertEqual(self.conn.request('STAT',dict(path='/copy/a'))['sha256'],hashlib.sha256(b'a'*65537).hexdigest())
                    self.conn.request('DELETE',dict(path='/copy',recursive=True))
                else: self.error('NOT_FOUND',self.conn,'STAT',dict(path='/copy'))
                self.assertEqual(len(self.conn.request('LIST',dict(path='/source'))['entries']),3); self.clean()

    def test_s25_database_busy_bounded_and_audit_failure_does_not_change_reply(self):
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            db.execute('BEGIN IMMEDIATE'); start=time.monotonic()
            self.error('SERVER_BUSY',self.conn,'MKDIR',dict(path='/busy'))
            elapsed=time.monotonic()-start; self.assertGreaterEqual(elapsed,2.8); self.assertLess(elapsed,9)
            self.assertEqual(self.conn.request('PING',{}),{}) # log transaction fails, command still succeeds
            db.rollback()
        self.conn.request('MKDIR',dict(path='/busy')); self.clean()
        self.conn.close(); self.server.stop()
        self.assertIn('audit: SERVER_BUSY',self.server.stderr); self.assertNotIn(PW,self.server.stderr)

    def test_s25_fifth_bad_login_replies_then_closes_only_that_socket(self):
        with self.server.raw() as sock:
            for rid in range(1,6):
                result=request(sock,rid,'LOGIN',dict(username='alice',password='wrong-password'))
                self.assertEqual(result['code'],'AUTH_FAILED')
            self.assertEqual(sock.recv(1),b'')
        self.assertEqual(self.conn.request('PWD',{})['cwd'],'/')

    def test_s26_unrepresentable_local_name_is_individual_manifest_failure(self):
        source=self.root/'unicode'; source.mkdir(); (source/'valid.txt').write_text('đẹp')
        fd=os.open(os.fsencode(source)+b'/bad-\xff',os.O_CREAT|os.O_WRONLY,0o600); os.close(fd)
        result=self.svc.upload_tree(source,'/unicode',QUIET,self.cancel)
        self.assertFalse(result.interrupted)
        self.assertEqual(next(i for i in result.items if i.relative_path=='valid.txt').status,'completed')
        self.assertEqual(sum(i.status=='failed' for i in result.items),1)
        self.assertEqual(load_manifest(manifest_path(result)),result)

    def test_s24_server_node_and_sparse_byte_boundaries(self):
        # Construct representative committed metadata directly to avoid 10,000
        # round trips. Requests under test still use the real C handlers.
        root=self.conn.request('MKDIR',dict(path='/nodes'))['entry']
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            owner=db.execute("SELECT id FROM users WHERE username='alice'").fetchone()[0]
            db.executemany("INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,?,?,'dir',0,'test','test')",[(owner,root['id'],f'n{i:05d}') for i in range(9999)])
        copied=self.conn.request('COPY',dict(src='/nodes',dst='/copied'))['entry']
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            self.assertEqual(db.execute('SELECT count(*) FROM resources WHERE parent_id=?',(copied['id'],)).fetchone()[0],9999)
            db.execute("INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,?,?,'dir',0,'test','test')",(owner,root['id'],'overflow'))
        for op,args in [('COPY',dict(src='/nodes',dst='/too_many')),('DELETE',dict(path='/nodes',recursive=True)),('MOVE',dict(src='/nodes',dst='/moved'))]:
            self.error('LIMIT_EXCEEDED',self.conn,op,args)
        self.error('NOT_FOUND',self.conn,'STAT',dict(path='/too_many'))
        with sqlite3.connect(self.server.data_dir/'app.db') as db: db.execute('DELETE FROM resources WHERE parent_id=? AND name=?',(root['id'],'overflow'))
        self.conn.request('DELETE',dict(path='/nodes',recursive=True)); self.conn.request('DELETE',dict(path='/copied',recursive=True))
        sizes=self.conn.request('MKDIR',dict(path='/sizes'))['entry']
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            for i,size in enumerate([2*1024**3]*5+[1]):
                blob=f'{i+1:032x}'
                with (self.server.data_dir/'blobs'/blob).open('wb') as f: f.truncate(size)
                db.execute("INSERT INTO resources(owner_id,parent_id,name,type,size,sha256,blob_id,created_at,updated_at) VALUES(?,?,?,'file',?,?,?,'test','test')",(owner,sizes['id'],f'f{i}',size,'0'*64,blob))
        self.error('LIMIT_EXCEEDED',self.conn,'COPY',dict(src='/sizes',dst='/too_big'))
        self.error('LIMIT_EXCEEDED',self.conn,'MOVE',dict(src='/sizes',dst='/moved'))
        self.conn.request('DELETE',dict(path='/sizes/f5',recursive=False))
        self.conn.request('MOVE',dict(src='/sizes',dst='/exact_10gib'))
        self.conn.request('DELETE',dict(path='/exact_10gib',recursive=True)); self.clean()

    def test_s24_client_rejects_oversized_discovered_tree(self):
        source=self.root/'many'; source.mkdir()
        for i in range(10000): (source/f'd{i}').mkdir()
        result=self.svc.upload_tree(source,'/too_many',QUIET,self.cancel)
        self.assertTrue(result.interrupted)
        self.assertEqual(result.items[-1].error_code,'LIMIT_EXCEEDED')
        self.assertEqual(result,load_manifest(manifest_path(result)))
        self.reconnect(); self.assertEqual(self.conn.request('LIST',dict(path='/too_many'))['entries'],[])

    def test_s04_reply_allocation_failure_after_commit_is_uncertain_not_error(self):
        source=self.root/'source'; source.write_bytes(b'x')
        def arm_after_data(*_): self.arm('commit_after','alloc')
        with self.assertRaises(UncertainUploadError) as caught:
            self.svc.upload(source,'/published',arm_after_data,self.cancel)
        self.hit('commit_after'); self.reconnect()
        self.assertTrue(self.svc.reconcile_upload(caught.exception.intent).reconciled); self.clean()

    def test_m4_complete_live_demo_script(self):
        import subprocess
        result=subprocess.run(['python3','-m','scripts.demo_checkpoint2','--port',str(self.server.port),'--size-mib','1'],cwd=ROOT,capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('CHECKPOINT 2 DEMO PASS',result.stdout)
        self.assertIn('"interrupted_upload_retried_from_zero": true',result.stdout)

    def test_s14_metadata_reply_allocation_failure_rolls_back_mutation(self):
        self.arm('insert_after','alloc')
        self.error('IO_ERROR',self.conn,'MKDIR',dict(path='/absent'))
        self.hit('insert_after'); self.error('NOT_FOUND',self.conn,'STAT',dict(path='/absent'))
        self.conn.request('MKDIR',dict(path='/source')); self.upload('/source/file',b'x')
        self.arm('insert_after','alloc')
        self.error('IO_ERROR',self.conn,'COPY',dict(src='/source',dst='/absent'))
        self.hit('insert_after'); self.error('NOT_FOUND',self.conn,'STAT',dict(path='/absent'))
        self.arm('mutation_staged','alloc')
        self.error('IO_ERROR',self.conn,'RENAME',dict(src='/source',dst='/renamed'))
        self.hit('mutation_staged'); self.error('NOT_FOUND',self.conn,'STAT',dict(path='/renamed'))
        self.assertEqual(len(self.conn.request('LIST',dict(path='/source'))['entries']),1); self.clean()

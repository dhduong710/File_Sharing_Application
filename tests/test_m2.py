"""M2: real C handlers, actual SQLite/blobs and Python client over TCP."""
import hashlib
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import tracemalloc
import unittest

from client import protocol
from client.errors import FspError, LocalFileError, ProtocolError, TransportError, UncertainUploadError
from client.folder import load_manifest, manifest_path
from client.models import UploadIntent
from client.transfer import TransferService
from support import RunningServer, receive, request

PW='testing-password'
QUIET=lambda *args:None


class M2Tests(unittest.TestCase):
    def setUp(self):
        self.server=RunningServer().__enter__()
        self.temp=tempfile.TemporaryDirectory(prefix='fsp-m2-client-')
        self.root=Path(self.temp.name)
        self.connections=[]
        self.conn=self.login('alice')
        self.svc=TransferService(self.conn)
        self.cancel=threading.Event()

    def tearDown(self):
        for c in self.connections: c.close()
        self.server.__exit__(None,None,None)
        self.temp.cleanup()

    def login(self,user):
        c=self.server.connection(); self.connections.append(c)
        c.request('REGISTER',dict(username=user,password=PW))
        c.request('LOGIN',dict(username=user,password=PW))
        return c

    def upload(self,path='/file.bin',data=b'\x00hello\xff' * 20000):
        src=self.root/'source'; src.write_bytes(data)
        return self.svc.upload(src,path,QUIET,self.cancel)

    def error(self,code,conn,op,args):
        with self.assertRaises(FspError) as caught: conn.request(op,args)
        self.assertEqual(caught.exception.code,code)

    def test_roundtrip_empty_binary_unicode_and_no_overwrite(self):
        for i,data in enumerate((b'',b'x',b'a'*65536,b'b'*65537,bytes(range(256))*401,b'\x00\xff')):
            path=f'/tệp {i}.bin'; result=self.upload(path,data)
            target=self.root/f'download{i}'
            got=self.svc.download(path,target,QUIET,self.cancel,dict(expected_id=result.entry['id'],expected_version=result.entry['version']))
            self.assertEqual(target.read_bytes(),data)
            self.assertEqual(got.sha256,hashlib.sha256(data).hexdigest())
            self.error('ALREADY_EXISTS',self.conn,'UPLOAD_INIT',dict(path=path,size=0,sha256=hashlib.sha256(b'').hexdigest()))
            with self.assertRaises(LocalFileError): self.svc.download(path,target,QUIET,self.cancel)
            self.assertTrue(self.conn.connected)
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])

    def test_100_mib_streaming_hash_and_bounded_memory(self):
        source=self.root/'large'; chunk=bytes(range(256))*256
        digest=hashlib.sha256()
        with source.open('wb') as f:
            for _ in range(1600): f.write(chunk); digest.update(chunk)
        rss_before=self.server_rss()
        tracemalloc.start()
        try:
            uploaded=self.svc.upload(source,'/100MiB.bin',QUIET,self.cancel)
            downloaded=self.svc.download('/100MiB.bin',self.root/'received',QUIET,self.cancel)
            _,peak=tracemalloc.get_traced_memory()
        finally: tracemalloc.stop()
        self.assertEqual(uploaded.sha256,digest.hexdigest())
        self.assertEqual(downloaded.sha256,digest.hexdigest())
        self.assertEqual(downloaded.size,100*1024*1024)
        self.assertLess(peak,8*1024*1024)
        self.assertLess(self.server_rss()-rss_before,24*1024)
        print(f'\nM2 100 MiB: SHA256={digest.hexdigest()}, Python peak={peak} bytes, server VmHWM={self.server_rss()} KiB')

    def server_rss(self):
        for line in Path(f'/proc/{self.server.process.pid}/status').read_text().splitlines():
            if line.startswith('VmHWM:'): return int(line.split()[1])
        raise AssertionError('Linux VmHWM unavailable')

    def test_upload_commit_errors_abort_and_cleanup(self):
        empty=hashlib.sha256(b'').hexdigest()
        for size,digest,data,expected in [(2,empty,b'a','SIZE_MISMATCH'),(1,empty,b'a','CHECKSUM_MISMATCH')]:
            ready=self.conn.request('UPLOAD_INIT',dict(path='/bad',size=size,sha256=digest))
            self.conn.send_data(ready['transfer_id'],0,data)
            self.error(expected,self.conn,'UPLOAD_COMMIT',dict(transfer_id=ready['transfer_id']))
            self.error('NOT_FOUND',self.conn,'STAT',dict(path='/bad'))
        ready=self.conn.request('UPLOAD_INIT',dict(path='/abort',size=1,sha256=empty))
        self.conn.request('TRANSFER_ABORT',dict(transfer_id=ready['transfer_id']))
        self.conn.request('MKDIR',dict(path='/after'))
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])

    def test_wrong_offset_id_and_op_during_upload_close(self):
        for index,mode in enumerate(('offset','id','op','schema','overflow')):
            c=self.login(f'bad_{index}'); s=c._socket
            ready=c.request('UPLOAD_INIT',dict(path='/bad',size=1,sha256='0'*64))
            if mode in ('offset','id','overflow'):
                c.send_data(ready['transfer_id']+(mode=='id'),1 if mode=='offset' else 0,b'ab' if mode=='overflow' else b'a')
            else:
                s.send(protocol.encode_frame(protocol.encode_control(dict(rid=c.last_rid+1,op='PING' if mode=='op' else 'UPLOAD_COMMIT',args={}))))
            with self.assertRaises(TransportError): c.recv_frame()
        deadline=time.monotonic()+3
        while list((self.server.data_dir/'staging').iterdir()) and time.monotonic()<deadline: time.sleep(.01)
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])

    def test_metadata_tree_copy_move_rename_delete_and_cwd(self):
        self.conn.request('MKDIR',dict(path='/tree'))
        self.conn.request('MKDIR',dict(path='/tree/empty'))
        original=self.upload('/tree/a.bin')
        self.conn.request('CD',dict(path='/tree'))
        copied=self.conn.request('COPY',dict(src='/tree',dst='/copy'))['entry']
        self.assertNotEqual(copied['id'],self.conn.request('STAT',dict(path='/tree'))['entry']['id'])
        file_copy=self.conn.request('STAT',dict(path='/copy/a.bin'))
        self.assertNotEqual(original.entry['id'],file_copy['entry']['id'])
        self.assertEqual(original.sha256,file_copy['sha256'])
        self.error('NOT_EMPTY',self.conn,'DELETE',dict(path='/tree',recursive=False))
        self.error('INVALID_PATH',self.conn,'COPY',dict(src='/tree',dst='/tree/cycle'))
        self.error('INVALID_PATH',self.conn,'MOVE',dict(src='/tree',dst='/tree/empty/cycle'))
        self.error('ALREADY_EXISTS',self.conn,'MOVE',dict(src='/tree',dst='/copy'))
        renamed=self.conn.request('RENAME',dict(src='/tree',dst='/renamed'))['entry']
        self.assertEqual(self.conn.request('PWD',{})['cwd'],'/')
        self.error('STALE_RESOURCE',self.conn,'DELETE',dict(path='/renamed',recursive=True,expected_id=renamed['id'],expected_version=renamed['version']-1))
        self.conn.request('MOVE',dict(src='/copy/a.bin',dst='/renamed/moved.bin'))
        self.conn.request('DELETE',dict(path='/renamed',recursive=True))
        self.conn.request('DELETE',dict(path='/copy',recursive=True))
        self.assertEqual(list((self.server.data_dir/'blobs').iterdir()),[])

    def share(self,path,user='bob',access='read'):
        self.conn.request('ACL_SET',dict(path=path,user=user,access=access))

    def test_acl_routes_search_dedup_and_cross_owner_copy(self):
        bob=self.login('bob')
        self.conn.request('MKDIR',dict(path='/private'))
        parent=self.conn.request('MKDIR',dict(path='/private/docs'))['entry']
        file=self.upload('/private/docs/REPORT.txt')
        self.share('/private/docs',access='read_write'); self.share('/private/docs/REPORT.txt')
        alias=f'/shared/alice/{parent["id"]}'
        direct=f'/shared/alice/{file.entry["id"]}'
        hits=bob.request('SEARCH',dict(query='report',base_path='/'))['entries']
        self.assertEqual(len(hits),1)
        self.assertEqual(hits[0]['path'],min(alias+'/REPORT.txt',direct))
        self.assertEqual(bob.request('ACL_GET',dict(path=alias))['grants'],[])
        self.error('ACCESS_DENIED',bob,'ACL_SET',dict(path=alias,user='alice',access='read'))
        self.error('INVALID_PATH',bob,'DELETE',dict(path=alias,recursive=True))
        self.share('/private/docs/REPORT.txt',access='none')
        self.error('ACCESS_DENIED',bob,'COPY',dict(src=alias,dst='/denied'))
        self.error('NOT_FOUND',bob,'STAT',dict(path='/denied'))
        self.share('/private/docs/REPORT.txt',access='inherit')
        copied=bob.request('COPY',dict(src=alias,dst='/mine'))['entry']
        self.assertEqual(copied['owner'],'bob')
        self.assertEqual(bob.request('ACL_GET',dict(path='/mine'))['grants'],[])
        self.assertEqual(bob.request('STAT',dict(path='/mine/REPORT.txt'))['sha256'],file.sha256)
        self.share('/private/docs',access='none')
        self.error('NOT_FOUND',bob,'STAT',dict(path=alias))
        self.assertEqual(bob.request('SEARCH',dict(query='report',base_path='/'))['entries'][0]['path'],'/mine/REPORT.txt')

    def test_acl_revocation_at_upload_commit_and_data_cleans(self):
        bob=self.login('bob'); folder=self.conn.request('MKDIR',dict(path='/shared_dir'))['entry']
        self.share('/shared_dir',access='read_write'); alias=f'/shared/alice/{folder["id"]}'
        ready=bob.request('UPLOAD_INIT',dict(path=alias+'/new',size=0,sha256=hashlib.sha256(b'').hexdigest()))
        self.share('/shared_dir',access='read')
        self.error('ACCESS_DENIED',bob,'UPLOAD_COMMIT',dict(transfer_id=ready['transfer_id']))
        self.assertEqual(self.conn.request('LIST',dict(path='/shared_dir'))['entries'],[])
        self.share('/shared_dir',access='read_write')
        ready=bob.request('UPLOAD_INIT',dict(path=alias+'/new',size=1,sha256='0'*64))
        self.share('/shared_dir',access='none')
        bob.send_data(ready['transfer_id'],0,b'a')
        with self.assertRaises(TransportError): bob.recv_frame()
        self.assertTrue(self.conn.connected)

    def test_reservations_block_overlapping_mutation_but_not_other_roots(self):
        bob=self.login('bob'); folder=self.conn.request('MKDIR',dict(path='/busy'))['entry']
        self.share('/busy',access='read_write'); alias=f'/shared/alice/{folder["id"]}'
        ready=bob.request('UPLOAD_INIT',dict(path=alias+'/a',size=0,sha256=hashlib.sha256(b'').hexdigest()))
        self.error('TRANSFER_CONFLICT',self.conn,'MKDIR',dict(path='/busy/sibling'))
        self.error('TRANSFER_CONFLICT',self.conn,'DELETE',dict(path='/busy',recursive=True))
        carol=self.login('carol'); carol.request('MKDIR',dict(path='/independent'))
        self.share('/busy',access='read_write') # ACL deliberately bypasses reservation
        bob.request('TRANSFER_ABORT',dict(transfer_id=ready['transfer_id']))
        self.conn.request('MKDIR',dict(path='/busy/sibling'))

    def test_folder_empty_nested_roundtrip_manifest_and_retry(self):
        source=self.root/'input'; (source/'empty').mkdir(parents=True); (source/'nested'/'đẹp').mkdir(parents=True)
        (source/'nested'/'đẹp'/'f').write_bytes(bytes(range(256))*1000)
        (source/'zero').touch()
        up=self.svc.upload_tree(source,'/tree',QUIET,self.cancel)
        self.assertFalse(up.interrupted); self.assertTrue(all(i.status=='completed' for i in up.items))
        self.assertEqual(up,load_manifest(manifest_path(up)))
        with self.assertRaises(LocalFileError): self.svc.upload_tree(source,'/tree',QUIET,self.cancel)
        self.assertEqual(up,load_manifest(manifest_path(up)))
        again=self.svc.upload_tree(source,'/tree',QUIET,self.cancel,up)
        self.assertTrue(all(i.status=='skipped' for i in again.items))
        target=self.root/'output'
        down=self.svc.download_tree('/tree',target,QUIET,self.cancel)
        self.assertFalse(down.interrupted); self.assertTrue(all(i.status=='completed' for i in down.items))
        self.assertTrue((target/'empty').is_dir())
        self.assertEqual((target/'nested'/'đẹp'/'f').read_bytes(),(source/'nested'/'đẹp'/'f').read_bytes())
        again=self.svc.download_tree('/tree',target,QUIET,self.cancel,down)
        self.assertTrue(all(i.status=='skipped' for i in again.items))
        (target/'zero').write_bytes(b'different')
        changed=self.svc.download_tree('/tree',target,QUIET,self.cancel,again)
        self.assertEqual(next(i for i in changed.items if i.relative_path=='zero').status,'failed')

    def test_folder_nonfatal_symlink_failure_and_cancel_manifest(self):
        source=self.root/'input'; source.mkdir(); (source/'a').write_bytes(b'a'*131072); (source/'b').write_bytes(b'b')
        (source/'link').symlink_to(source/'b')
        result=self.svc.upload_tree(source,'/tree',QUIET,self.cancel)
        self.assertFalse(result.interrupted)
        self.assertEqual(next(i for i in result.items if i.relative_path=='link').status,'failed')
        self.assertEqual(next(i for i in result.items if i.relative_path=='b').status,'completed')
        def cancel(*_): self.cancel.set()
        result=self.svc.upload_tree(source,'/cancel',cancel,self.cancel)
        self.assertTrue(result.interrupted); self.assertFalse(self.conn.connected)
        self.assertEqual(result,load_manifest(manifest_path(result)))

    def test_local_symlink_ancestor_and_target_rejected(self):
        self.upload('/file',b'test')
        real=self.root/'real'; real.mkdir(); alias=self.root/'alias'; alias.symlink_to(real,target_is_directory=True)
        with self.assertRaises(LocalFileError): self.svc.download('/file',alias/'file',QUIET,self.cancel)
        self.assertEqual(list(real.iterdir()),[])
        target=self.root/'target'; target.symlink_to(real/'file')
        with self.assertRaises(LocalFileError): self.svc.download('/file',target,QUIET,self.cancel)
        self.assertTrue(self.conn.connected)

    def test_lost_commit_reply_reconciles_without_replay(self):
        src=self.root/'source'; src.write_bytes(b'content')
        original=self.conn.request
        def lost(op,args):
            result=original(op,args)
            if op=='UPLOAD_COMMIT':
                self.conn.close(); raise TransportError('Injected lost final reply')
            return result
        self.conn.request=lost
        with self.assertRaises(UncertainUploadError) as caught: self.svc.upload(src,'/uncertain',QUIET,self.cancel)
        self.conn.request=original
        self.reconnect()
        recovered=self.svc.reconcile_upload(caught.exception.intent)
        self.assertTrue(recovered.reconciled)
        with self.assertRaises(FspError) as error: self.svc.reconcile_upload(UploadIntent('/uncertain',7,'0'*64))
        self.assertEqual(error.exception.code,'ALREADY_EXISTS')

    def reconnect(self):
        self.conn.close()
        self.conn.connect('127.0.0.1',self.server.port)
        deadline=time.monotonic()+3
        while True:
            try: self.conn.request('LOGIN',dict(username='alice',password=PW)); return
            except FspError as e:
                if e.code!='ALREADY_LOGGED_IN' or time.monotonic()>deadline: raise
                time.sleep(.02)

    def test_download_bad_hash_or_offset_removes_part_and_closes(self):
        self.upload('/file',b'payload'*20000)
        original=self.conn.recv_frame
        def corrupt():
            frame=original()
            if frame.kind==2:
                tid,offset,data=protocol.decode_data(frame)
                return protocol.encode_data(tid,offset+1,data)
            return frame
        self.conn.recv_frame=corrupt
        with self.assertRaises(ProtocolError): self.svc.download('/file',self.root/'bad',QUIET,self.cancel)
        self.assertFalse((self.root/'bad').exists())
        self.assertFalse(list(self.root.glob('*.part')))
        self.assertFalse(self.conn.connected)

    def test_source_mutation_aborts_before_publish(self):
        src=self.root/'source'; src.write_bytes(b'a'*131072)
        def change(*_):
            with src.open('r+b') as f: f.write(b'changed')
        with self.assertRaises(LocalFileError): self.svc.upload(src,'/changed',change,self.cancel)
        self.assertFalse(self.conn.connected)
        self.reconnect()
        self.error('NOT_FOUND',self.conn,'STAT',dict(path='/changed'))
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])

    def test_audit_private_pagination_sanitization_and_transfer_outcomes(self):
        bob=self.login('bob'); bob.request('MKDIR',dict(path='/secret'))
        self.upload('/file',b'abc'); self.svc.download('/file',self.root/'download',QUIET,self.cancel)
        logs=[]; cursor=0
        while True:
            page=self.conn.request('LOG_LIST',dict(cursor=cursor,limit=2)); logs.extend(page['entries'])
            if page['next_cursor'] is None: break
            self.assertEqual(page['next_cursor'],cursor+len(page['entries']))
            cursor=page['next_cursor']
        self.assertNotIn('LOG_LIST',[e['op'] for e in logs])
        self.assertNotIn(PW,str(logs)); self.assertNotIn('/secret',str(logs))
        self.assertEqual([e['bytes'] for e in logs if e['op']=='UPLOAD'],[3])
        self.assertEqual([e['outcome'] for e in logs if e['op']=='DOWNLOAD'],['sent'])
        self.assertEqual([e['id'] for e in logs],sorted(set(e['id'] for e in logs)))

    def test_search_pagination_and_recursive_permissions_are_atomic(self):
        bob=self.login('bob')
        root=self.conn.request('MKDIR',dict(path='/tree'))['entry']
        for name in ['a.TXT','b.txt','c.bin']: self.upload('/tree/'+name,b'x')
        self.share('/tree',access='read_write'); self.share('/tree/b.txt',access='read')
        alias=f'/shared/alice/{root["id"]}'
        self.error('ACCESS_DENIED',bob,'DELETE',dict(path=alias+'/b.txt',recursive=False))
        self.conn.request('MKDIR',dict(path='/tree/sub'))
        self.upload('/tree/sub/deep',b'x'); self.share('/tree/sub/deep',access='none')
        self.error('ACCESS_DENIED',bob,'DELETE',dict(path=alias+'/sub',recursive=True))
        self.assertEqual(self.conn.request('STAT',dict(path='/tree/sub/deep'))['entry']['size'],1)
        page=bob.request('SEARCH',dict(query='txt',base_path=alias,limit=1))
        self.assertEqual(len(page['entries']),1); self.assertEqual(page['next_cursor'],1)
        next_page=bob.request('SEARCH',dict(query='txt',base_path=alias,limit=1,cursor=1))
        self.assertIsNone(next_page['next_cursor'])
        self.assertNotEqual(page['entries'][0]['id'],next_page['entries'][0]['id'])

    def test_committed_blob_survives_restart_and_partial_stage_is_swept(self):
        result=self.upload('/persist',b'persistent')
        self.conn.close(); self.server.stop()
        (self.server.data_dir/'staging'/('a'*32+'.part')).write_bytes(b'partial')
        (self.server.data_dir/'blobs'/('b'*32)).write_bytes(b'orphan')
        self.server.start(); self.reconnect()
        self.assertEqual(self.conn.request('STAT',dict(path='/persist'))['sha256'],result.sha256)
        self.svc.download('/persist',self.root/'saved',QUIET,self.cancel)
        self.assertEqual((self.root/'saved').read_bytes(),b'persistent')
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])
        self.assertEqual(len(list((self.server.data_dir/'blobs').iterdir())),1)

    def test_short_real_demo_script(self):
        import subprocess
        from support import ROOT
        result=subprocess.run(['python3','-m','scripts.demo_m2','--port',str(self.server.port),'--size-mib','1'],cwd=ROOT,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('M2 DEMO PASS',result.stdout)

    def test_physical_depth_limit_cannot_be_bypassed_via_shared_alias(self):
        bob=self.login('bob'); path=''
        for i in range(32):
            path+='/d'
            entry=self.conn.request('MKDIR',dict(path=path))['entry']
        self.share(path,access='read_write')
        alias=f'/shared/alice/{entry["id"]}'
        self.error('LIMIT_EXCEEDED',bob,'MKDIR',dict(path=alias+'/too_deep'))
        self.error('LIMIT_EXCEEDED',bob,'UPLOAD_INIT',dict(path=alias+'/too_deep',size=0,sha256=hashlib.sha256(b'').hexdigest()))
        self.upload('/file',b'x')
        self.error('LIMIT_EXCEEDED',self.conn,'COPY',dict(src='/file',dst=path+'/too_deep'))

    def test_disconnect_download_cleanup_and_retry_from_zero(self):
        self.upload('/file',b'x'*65537)
        def cut(*_): self.conn.close()
        with self.assertRaises(TransportError): self.svc.download('/file',self.root/'partial',cut,self.cancel)
        self.assertFalse((self.root/'partial').exists()); self.assertFalse(list(self.root.glob('*.part')))
        self.reconnect()
        result=self.svc.download('/file',self.root/'partial',QUIET,self.cancel)
        self.assertEqual(result.size,65537)

    def test_revoke_during_download_closes_stream_without_local_final(self):
        bob=self.login('bob')
        uploaded=self.upload('/large',b'x'*(8*1024*1024))
        self.share('/large')
        alias=f'/shared/alice/{uploaded.entry["id"]}'
        revoked=False
        def revoke(*_):
            nonlocal revoked
            if not revoked:
                revoked=True
                self.share('/large',access='none')
        with self.assertRaises(TransportError): TransferService(bob).download(alias,self.root/'revoked',revoke,self.cancel)
        self.assertTrue(revoked)
        self.assertFalse((self.root/'revoked').exists())
        self.assertFalse(list(self.root.glob('*.part')))
        self.assertFalse(bob.connected)

    def test_folder_rejects_synthetic_root_and_unsafe_manifest(self):
        from dataclasses import replace
        from client.models import FolderTransferResult, ManifestItem
        result=self.svc.download_tree('/shared',self.root/'shared',QUIET,self.cancel)
        self.assertEqual(result.items[0].status,'failed')
        self.assertEqual(result.items[0].error_code,'INVALID_PATH')
        bad=FolderTransferResult('download',self.root/'shared','/shared',(ManifestItem('../escape','file','completed',0,None,None),),False)
        with self.assertRaises(LocalFileError): self.svc.download_tree('/shared',self.root/'shared',QUIET,self.cancel,bad)
        with self.assertRaises(LocalFileError): self.svc.download_tree('/elsewhere',self.root/'shared',QUIET,self.cancel,replace(result,remote_root='/different'))

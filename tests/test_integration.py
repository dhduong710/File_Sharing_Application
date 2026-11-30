import concurrent.futures
import hashlib
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
import time
import unittest

from client.connection import FspConnection
from client.errors import FspError, TransportError
from client import protocol
from support import ROOT, RunningServer, receive, request

PASSWORD='only-test-password-123'


class M1IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.server=RunningServer().__enter__()
        self.connections=[]

    def tearDown(self):
        for c in self.connections: c.close()
        self.server.__exit__(None,None,None)

    def conn(self):
        c=self.server.connection(); self.connections.append(c); return c

    def account(self,c,name):
        args={'username':name,'password':PASSWORD}
        c.request('REGISTER',args)
        return c.request('LOGIN',args)

    def error(self,code,fn):
        with self.assertRaises(FspError) as context: fn()
        self.assertEqual(context.exception.code,code)

    def test_real_vertical_slice_two_users_and_duplicate_login(self):
        alice,bob,duplicate=self.conn(),self.conn(),self.conn()
        self.assertEqual(alice.request('PING',{}),{})
        a=self.account(alice,'alice'); b=self.account(bob,'bob')
        self.assertNotEqual(a['session_id'],b['session_id'])
        self.assertEqual(a['cwd'],'/')
        self.error('ALREADY_LOGGED_IN',lambda:duplicate.request('LOGIN',{'username':'alice','password':PASSWORD}))
        made=alice.request('MKDIR',{'path':'/docs'})['entry']
        self.assertEqual(made['owner'],'alice')
        self.assertEqual(made['version'],1)
        self.assertEqual([e['name'] for e in alice.request('LIST',{'path':'/'})['entries']],['docs','shared'])
        self.assertEqual([e['name'] for e in bob.request('LIST',{'path':'/'})['entries']],['shared'])
        self.assertEqual(alice.request('CD',{'path':'docs'}),{'cwd':'/docs'})
        self.assertEqual(alice.request('PWD',{}),{'cwd':'/docs'})
        self.assertEqual(bob.request('PWD',{}),{'cwd':'/'})
        self.assertEqual(alice.request('LOGOUT',{}),{})
        self.assertFalse(alice.connected)
        duplicate.request('LOGIN',{'username':'alice','password':PASSWORD})
        self.assertEqual(duplicate.request('PWD',{}),{'cwd':'/'})

    def test_account_uniqueness_wrong_password_and_salted_kdf(self):
        c,d=self.conn(),self.conn(); self.account(c,'alice')
        self.error('ALREADY_EXISTS',lambda:d.request('REGISTER',{'username':'alice','password':PASSWORD}))
        self.error('AUTH_FAILED',lambda:d.request('LOGIN',{'username':'alice','password':'incorrect-password'}))
        self.error('AUTH_FAILED',lambda:d.request('LOGIN',{'username':'missing','password':'incorrect-password'}))
        d.request('REGISTER',{'username':'bob','password':PASSWORD})
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            rows=db.execute('SELECT salt,password_hash,kdf_iterations FROM users ORDER BY id').fetchall()
            self.assertEqual(len(rows),2)
            self.assertNotEqual(rows[0][0],rows[1][0]); self.assertNotEqual(rows[0][1],rows[1][1])
            for salt,digest,count in rows:
                self.assertEqual(count,600000)
                self.assertEqual(digest,hashlib.pbkdf2_hmac('sha256',PASSWORD.encode(),salt,count))
            dump='\n'.join(db.iterdump())
            self.assertNotIn(PASSWORD,dump); self.assertNotIn('incorrect-password',dump)
            self.assertEqual(db.execute('SELECT count(*) FROM resources WHERE parent_id IS NULL').fetchone()[0],2)

    def test_password_minimum_counts_utf8_bytes(self):
        c=self.conn()
        args={'username':'alice','password':'é'*4}
        c.request('REGISTER',args)
        self.assertEqual(c.request('LOGIN',args)['username'],'alice')
        with self.server.raw() as raw:
            self.assertEqual(request(raw,1,'REGISTER',{'username':'bob','password':'é'*3})['code'],'INVALID_REQUEST')

    def test_read_acl_routes_never_escape_direct_grant_anchor(self):
        alice,bob=self.conn(),self.conn()
        self.account(alice,'alice'); b=self.account(bob,'bob')
        parent=alice.request('MKDIR',{'path':'/private'})['entry']
        child=alice.request('MKDIR',{'path':'/private/granted'})['entry']
        # Seed a grant as a test fixture. ACL_SET itself is an M2 deliverable.
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            db.execute("INSERT INTO acl VALUES(?,?,'read')",(child['id'],b['user_id']))
        alias=f"/shared/alice/{child['id']}"
        self.assertEqual(bob.request('CD',{'path':alias})['cwd'],alias)
        self.assertEqual(bob.request('CD',{'path':'..'})['cwd'],'/shared/alice')
        self.error('NOT_FOUND',lambda:bob.request('CD',{'path':f"/shared/alice/{parent['id']}"}))
        self.error('ACCESS_DENIED',lambda:bob.request('MKDIR',{'path':alias+'/blocked'}))
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            db.execute("UPDATE acl SET access='read_write' WHERE resource_id=?",(child['id'],))
        entry=bob.request('MKDIR',{'path':alias+'/allowed'})['entry']
        self.assertEqual(entry['owner'],'alice')
        self.assertEqual(entry['access'],'read_write')

    def test_missing_blob_and_unknown_schema_fail_closed_on_restart(self):
        c=self.conn(); identity=self.account(c,'alice'); c.close(); self.server.stop()
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            db.execute('PRAGMA user_version=2')
        args=[str(ROOT/'build/fsp_server'),'--port','0','--data-dir',str(self.server.data_dir)]
        result=subprocess.run(args,capture_output=True,text=True,timeout=5)
        self.assertNotEqual(result.returncode,0); self.assertNotIn('READY',result.stdout)
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            db.execute('PRAGMA user_version=1')
            parent=db.execute('SELECT id FROM resources WHERE parent_id IS NULL').fetchone()[0]
            db.execute("INSERT INTO resources(owner_id,parent_id,name,type,blob_id,size,sha256,created_at,updated_at) VALUES(?,?,'lost','file',?,1,?,'now','now')",(identity['user_id'],parent,'b'*32,'0'*64))
        result=subprocess.run(args,capture_output=True,text=True,timeout=5)
        self.assertNotEqual(result.returncode,0); self.assertNotIn('READY',result.stdout)
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            self.assertEqual(db.execute("SELECT count(*) FROM resources WHERE name='lost'").fetchone()[0],1)

    def test_simultaneous_duplicate_login_has_exactly_one_winner(self):
        c=self.conn(); c.request('REGISTER',{'username':'alice','password':PASSWORD})
        barrier=threading.Barrier(2); finish=threading.Barrier(2)
        def attempt():
            conn=self.server.connection()
            try:
                barrier.wait(timeout=5)
                try: conn.request('LOGIN',{'username':'alice','password':PASSWORD}); result='OK'
                except FspError as exc: result=exc.code
                finish.wait(timeout=5)
                return result
            finally: conn.close()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda _:attempt(),range(2)))
        self.assertCountEqual(results,['OK','ALREADY_LOGGED_IN'])

    def test_eof_releases_claim_and_idle_client_does_not_block_others(self):
        alice,bob=self.conn(),self.conn(); self.account(alice,'alice'); self.account(bob,'bob')
        start=time.monotonic(); bob.request('MKDIR',{'path':'/responsive'})
        self.assertLess(time.monotonic()-start,3)
        alice.close(); retry=self.conn()
        deadline=time.monotonic()+5
        while True:
            try: retry.request('LOGIN',{'username':'alice','password':PASSWORD}); break
            except FspError as exc:
                if exc.code!='ALREADY_LOGGED_IN' or time.monotonic()>deadline: raise
        self.assertEqual(retry.request('PWD',{}),{'cwd':'/'})

    def test_paths_pagination_guards_and_synthetic_shared(self):
        c=self.conn(); self.account(c,'alice')
        for name in ('zeta','alpha','middle'):
            c.request('MKDIR',{'path':'/'+name})
        cursor=0; names=[]
        while cursor is not None:
            page=c.request('LIST',{'path':'/','cursor':cursor,'limit':1})
            names.extend(e['name'] for e in page['entries']); cursor=page['next_cursor']
        self.assertEqual(names,['alpha','middle','shared','zeta'])
        self.assertEqual(c.request('LIST',{'path':'/shared'}),{'entries':[],'next_cursor':None})
        self.assertEqual(c.request('CD',{'path':'/alpha/../middle/.'}),{'cwd':'/middle'})
        self.assertEqual(c.request('CD',{'path':'../../..'}),{'cwd':'/'})
        for path in ('/shared/new','/shared','/bad//name','/x\\y','/x\x01y','/x\u0085y','/missing/child'):
            with self.subTest(path=path),self.assertRaises(FspError): c.request('MKDIR',{'path':path})
        stat=c.request('STAT',{'path':'/alpha'})
        self.assertIsNone(stat['sha256'])
        self.error('STALE_RESOURCE',lambda:c.request('STAT',{'path':'/alpha','expected_id':stat['entry']['id'],'expected_version':2}))
        self.error('INVALID_REQUEST',lambda:c.request('STAT',{'path':'/shared','expected_id':1,'expected_version':1}))

    def test_real_state_precedence_and_invalid_requests_preserve_connection(self):
        with self.server.raw() as raw:
            self.assertEqual(request(raw,1,'PWD',{})['code'],'AUTH_REQUIRED')
            self.assertEqual(request(raw,2,'WHATEVER',{})['code'],'UNKNOWN_OP')
            self.assertEqual(request(raw,3,'PING',{'extra':1})['code'],'INVALID_REQUEST')
            raw.sendall(protocol.encode_frame(protocol.encode_control({'rid':4,'op':'PING'})))
            self.assertEqual(protocol.decode_control(receive(raw).payload)['code'],'INVALID_REQUEST')
            self.assertEqual(request(raw,5,'REGISTER',{'username':'alice','password':PASSWORD})['status'],'OK')
            self.assertEqual(request(raw,6,'LOGIN',{'username':'alice','password':PASSWORD})['status'],'OK')
            self.assertEqual(request(raw,7,'LOGIN',{})['code'],'ALREADY_AUTHENTICATED')
            self.assertEqual(request(raw,8,'UPLOAD_COMMIT',{})['code'],'INVALID_STATE')
            self.assertEqual(request(raw,9,'PING',{})['status'],'OK')

    def test_strict_c_parser_closes_malformed_connections_only(self):
        survivor=self.conn()
        payloads=[b'{"rid":1,"rid":2,"op":"PING","args":{}}',
                  b'{"rid":1,"op":"PING","args":{"n":1.0}}',
                  b'{"rid":1e0,"op":"PING","args":{}}',
                  b'{"rid":-0,"op":"PING","args":{}}',
                  b'{"rid":true,"op":"PING","args":{}}',
                  b'{"rid":1,"op":"PING","args":{"x":"\\u0000"}}',
                  b'{"rid":1,"op":"PING","args":{"x":"\\ud800"}}',
                  b'{"rid":1,"op":"PING","args":{"x":"\xff"}}',
                  b'{"rid":9007199254740992,"op":"PING","args":{}}',
                  b'{"rid":1,"op":"PING","args":{}}{}',
                  b'{"rid":1,"op":"PING","args":{"x":'+b'['*15+b'0'+b']'*15+b'}}']
        for payload in payloads:
            with self.subTest(payload=payload),self.server.raw() as raw:
                raw.sendall(protocol.encode_frame(protocol.Frame(1,payload)))
                try: self.assertEqual(raw.recv(1),b'')
                except ConnectionResetError: pass
            self.assertEqual(survivor.request('PING',{}),{})
        with self.server.raw() as raw:
            self.assertEqual(request(raw,1,'PING',{})['status'],'OK')
            raw.sendall(protocol.encode_frame(protocol.encode_control({'rid':1,'op':'PING','args':{}})))
            self.assertEqual(raw.recv(1),b'')
        with self.server.raw() as raw:
            raw.sendall(protocol.encode_frame(protocol.encode_data(123,0,b'X')))
            self.assertEqual(raw.recv(1),b'')

    def test_fragmented_real_requests_and_recoverable_errors(self):
        with self.server.raw() as raw:
            frame=protocol.encode_frame(protocol.encode_control({'rid':1,'op':'PING','args':{}}))
            for part in (frame[:1],frame[1:3],frame[3:12],frame[12:]): raw.sendall(part)
            self.assertEqual(protocol.decode_control(receive(raw).payload),{'rid':1,'status':'OK','data':{}})
            request(raw,2,'REGISTER',{'username':'alice','password':PASSWORD})
            request(raw,3,'LOGIN',{'username':'alice','password':PASSWORD})
            for rid,args in enumerate(({'path':True},{'path':'/','limit':True},{'path':'/','limit':0},
                                       {'path':'/','unexpected':1}),4):
                self.assertEqual(request(raw,rid,'LIST',args)['code'],'INVALID_REQUEST')
            self.assertEqual(request(raw,8,'PWD',{})['data'],{'cwd':'/'})

    def test_persistence_restart_sweep_and_data_directory_lock(self):
        c=self.conn(); self.account(c,'alice'); c.request('MKDIR',{'path':'/persisted'})
        # A second server cannot sweep a live server's storage.
        other=subprocess.run([str(ROOT/'build/fsp_server'),'--port','0','--data-dir',str(self.server.data_dir)],capture_output=True,text=True,timeout=5)
        self.assertNotEqual(other.returncode,0); self.assertIn('SERVER_BUSY',other.stderr)
        c.close(); self.server.stop()
        (self.server.data_dir/'staging/stale.part').write_bytes(b'partial')
        (self.server.data_dir/'blobs'/('a'*32)).write_bytes(b'orphan')
        self.server.start(); fresh=self.conn()
        fresh.request('LOGIN',{'username':'alice','password':PASSWORD})
        self.assertIn('persisted',[e['name'] for e in fresh.request('LIST',{'path':'/'})['entries']])
        self.assertEqual(list((self.server.data_dir/'staging').iterdir()),[])
        self.assertEqual(list((self.server.data_dir/'blobs').iterdir()),[])

    def test_32_workers_excess_close_and_shutdown_drain(self):
        sockets=[]
        try:
            for _ in range(32):
                raw=self.server.raw(); sockets.append(raw)
                self.assertEqual(request(raw,1,'PING',{})['status'],'OK')
            with self.server.raw() as excess: self.assertEqual(excess.recv(1),b'')
            self.server.stop()
            for raw in sockets: self.assertEqual(raw.recv(1),b'')
        finally:
            for raw in sockets: raw.close()

    def test_cli_invalid_arguments(self):
        for args in (['--port','-1'],['--port','65536'],['--wat','x'],['--port']):
            result=subprocess.run([str(ROOT/'build/fsp_server'),*args],capture_output=True,text=True,timeout=5)
            self.assertEqual(result.returncode,2); self.assertIn('Usage:',result.stderr)

    def test_demo_script_uses_real_server(self):
        result=subprocess.run(['python3','-m','scripts.demo_m1','--port',str(self.server.port)],
                              cwd=ROOT,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('M1 DEMO PASS',result.stdout)


if __name__=='__main__': unittest.main()

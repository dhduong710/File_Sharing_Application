"""M0 checks: independent schema validation, C consumers and fresh SQL DB."""
import copy
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tempfile
import unittest

from jsonschema import Draft7Validator
from client import protocol as wire
from client.errors import ProtocolError, UncertainUploadError
from client.models import UploadIntent

ROOT = Path(__file__).resolve().parents[1]
P = wire.CONSTANTS
FIXTURES = json.loads((ROOT/'shared/fixtures/control.json').read_text())
FRAMES = json.loads((ROOT/'shared/fixtures/frames.json').read_text())


class SchemaContractTests(unittest.TestCase):
    def test_generated_files_are_current(self):
        subprocess.run(['python3','scripts/generate_contract.py','--check'],cwd=ROOT,check=True)

    def test_all_commands_have_independent_valid_schema_and_fixture(self):
        self.assertEqual(list(wire.COMMANDS),P['ops'])
        self.assertEqual([f['request']['op'] for f in FIXTURES],P['ops'])
        self.assertEqual(len(P['ops']),21)
        for fixture in FIXTURES:
            req, res = fixture['request'], fixture['response']
            with self.subTest(op=req['op']):
                for key,value in [('args',req['args']),('ok_data',res['data'])]:
                    schema=wire.COMMANDS[req['op']][key]
                    Draft7Validator.check_schema(schema)
                    Draft7Validator(schema).validate(value)
                    wire.validate_schema(value,schema)
                wire.validate_request(req)
                wire.validate_response(res,req['op'],7)
                self.assertEqual(wire.decode_control(wire.encode_control(req).payload),req)

    def test_every_object_rejects_unknown_and_missing_required_fields(self):
        for fixture in FIXTURES:
            op=fixture['request']['op']
            for key,value in [('args',fixture['request']['args']),('ok_data',fixture['response']['data'])]:
                schema=wire.COMMANDS[op][key]
                invalid={**value,'unknown':1}
                with self.subTest(op=op,part=key,case='unknown'):
                    self.assertFalse(Draft7Validator(schema).is_valid(invalid))
                    with self.assertRaises(ProtocolError): wire.validate_schema(invalid,schema)
                for field in schema['required']:
                    invalid={k:v for k,v in value.items() if k != field}
                    with self.subTest(op=op,part=key,missing=field):
                        with self.assertRaises(ProtocolError): wire.validate_schema(invalid,schema)

    def test_guard_requires_both_positive_fields(self):
        for op in ('STAT','RENAME','MOVE','COPY','DELETE','ACL_GET','ACL_SET','DOWNLOAD_INIT'):
            schema=wire.COMMANDS[op]['args']
            base=next(f['request']['args'] for f in FIXTURES if f['request']['op']==op)
            base={k:v for k,v in base.items() if not k.startswith('expected_')}
            for invalid in ({**base,'expected_id':1},{**base,'expected_version':1},
                            {**base,'expected_id':0,'expected_version':1},
                            {**base,'expected_id':True,'expected_version':1}):
                with self.subTest(op=op,args=invalid):
                    self.assertFalse(Draft7Validator(schema).is_valid(invalid))
                    with self.assertRaises(ProtocolError): wire.validate_schema(invalid,schema)
            wire.validate_schema({**base,'expected_id':1,'expected_version':1},schema)

    def test_utf8_byte_limits_and_boundaries(self):
        schema=wire.COMMANDS['SEARCH']['args']
        wire.validate_schema({'query':'é'*64,'base_path':'/'},schema)
        with self.assertRaises(ProtocolError):
            wire.validate_schema({'query':'é'*65,'base_path':'/'},schema)
        for size in (-1,P['file_max']+1,True,1.0):
            args=copy.deepcopy(next(f['request']['args'] for f in FIXTURES if f['request']['op']=='UPLOAD_INIT'))
            args['size']=size
            with self.subTest(size=size), self.assertRaises(ProtocolError):
                wire.validate_schema(args,wire.COMMANDS['UPLOAD_INIT']['args'])
        credentials=wire.COMMANDS['REGISTER']['args']
        wire.validate_schema({'username':'alice','password':'é'*4},credentials)
        with self.assertRaises(ProtocolError):
            wire.validate_schema({'username':'alice','password':'é'*3},credentials)

    def test_strict_json_rejects_invalid_lexical_values(self):
        invalid=[b'{"rid":1,"rid":2}',b'{"n":1.0}',b'{"n":1e0}',b'{"n":-0}',
                 b'{"n":-1}',b'{"n":NaN}',b'{"n":Infinity}',b'{"n":9007199254740992}',
                 b'{"x":"\\u0000"}',b'{"x":"\\ud800"}',b'{"x":"\\udc00"}',b'{"x":"\xff"}',
                 b'{}{}',b'[]',b'\xef\xbb\xbf{}',b'{"x":'+b'['*16+b'0'+b']'*16+b'}']
        for payload in invalid:
            with self.subTest(payload=payload),self.assertRaises(ProtocolError):
                wire.decode_control(payload)
        self.assertEqual(wire.decode_control(b'{"x":"\\ud83d\\ude00"}'),{'x':'😀'})
        wire.decode_control(b'{"x":'+b'['*15+b'0'+b']'*15+b'}')

    def test_response_correlation_error_and_done(self):
        wire.validate_response(FRAMES['error'],'PWD',7)
        wire.validate_done(FRAMES['event'],7)
        for res in ({'rid':True,'status':'OK','data':{}},
                    {'rid':8,'status':'OK','data':{}},
                    {'rid':7,'status':'OK','data':{},'extra':1},
                    {'rid':7,'status':'ERROR','code':'OK','message':'bad'}):
            with self.subTest(response=res), self.assertRaises(ProtocolError):
                wire.validate_response(res,'PING',7)
        with self.assertRaises(ProtocolError): wire.validate_done(FRAMES['event'],8)
        with self.assertRaises(ProtocolError):
            wire.validate_request({'rid':7,'op':'PING','args':{}},7)

    def test_entry_identity_and_stat_hash_semantics(self):
        base=copy.deepcopy(next(f['response']['data'] for f in FIXTURES if f['request']['op']=='STAT'))
        invalid=[]
        for changes in ({'id':0},{'version':0},{'type':'dir','size':1}):
            data=copy.deepcopy(base); data['entry'].update(changes); invalid.append(data)
        data=copy.deepcopy(base); data['sha256']=None; invalid.append(data)
        data=copy.deepcopy(base); data['entry']['type']='dir'; invalid.append(data)
        schema=wire.COMMANDS['STAT']['ok_data']
        for data in invalid:
            with self.subTest(data=data):
                self.assertFalse(Draft7Validator(schema).is_valid(data))
                with self.assertRaises(ProtocolError): wire.validate_schema(data,schema)
        synthetic={'entry':{'id':0,'name':'shared','path':'/shared','type':'dir',
                            'size':0,'owner':'','version':0,'access':'read'},'sha256':None}
        wire.validate_schema(synthetic,schema)
        Draft7Validator(schema).validate(synthetic)

    def test_python_consumer_interfaces_and_uncertain_intent(self):
        from client.connection import FspConnection
        from client.controller import AppController
        from client.transfer import TransferService
        for cls,names in [(FspConnection,['connect','request','send_data','recv_frame','close','interrupt']),
                          (AppController,['submit','cancel','disconnect','close','set_session']),
                          (TransferService,['upload','download','upload_tree','download_tree','reconcile_upload'])]:
            for name in names: self.assertTrue(callable(getattr(cls,name)))
        intent=UploadIntent('/a',0,'0'*64)
        self.assertIs(UncertainUploadError(intent,'unknown').intent,intent)
        from client.errors import TransportError
        with self.assertRaises(TransportError): FspConnection().request('PING', {})


class HeaderContractTests(unittest.TestCase):
    def test_each_header_is_self_contained_idempotent_and_combines(self):
        headers=sorted((ROOT/'server/include').glob('*.h'))
        self.assertEqual({h.name for h in headers}, {
            'fsp_common.h','fsp_types.h','fsp_context.h','net.h','frame.h',
            'dispatch.h','transfer.h','reservation.h','auth.h','session.h',
            'acl.h','audit.h','db.h','resource.h','path.h','ops.h','search.h'})
        compiler=shlex.split(os.environ.get('CC','cc'))
        for names in [[h.name] for h in headers]+[[h.name for h in headers]]:
            source=''.join(f'#include "{h}"\n#include "{h}"\n' for h in names)
            source+='int main(void) { return 0; }\n'
            with self.subTest(headers=names):
                subprocess.run(compiler+['-std=c11','-Wall','-Wextra','-Werror','-pedantic',
                    '-I'+str(ROOT/'server/include'),'-x','c','-fsyntax-only','-'],input=source,text=True,check=True,capture_output=True)

    def test_compiled_c_constants_types_and_error_names_match_python(self):
        mapping={'magic':'MAGIC','version':'VERSION','control_kind':'CONTROL','data_kind':'DATA',
                 'header_bytes':'HEADER','data_header_bytes':'DATA_HEADER','control_max':'CONTROL_MAX',
                 'data_max':'DATA_MAX','chunk_max':'CHUNK_MAX','rid_max':'RID_MAX','json_int_max':'JSON_MAX',
                 'file_max':'FILE_MAX','tree_bytes_max':'TREE_MAX','tree_nodes_max':'NODE_MAX',
                 'depth_max':'DEPTH_MAX','path_max_bytes':'PATH_MAX','name_max_bytes':'NAME_MAX',
                 'username_max_bytes':'USER_MAX','password_max_bytes':'PASSWORD_MAX','page_max':'PAGE_MAX',
                 'page_default':'PAGE_DEFAULT','client_max':'CLIENT_MAX','port':'PORT','idle_seconds':'IDLE_MS',
                 'ping_seconds':'PING_MS','no_progress_seconds':'PROGRESS_MS','frame_seconds':'FRAME_MS',
                 'db_busy_ms':'DB_BUSY_MS','kdf_iterations':'KDF_ITERATIONS'}
        source='#include "fsp_types.h"\n#include <stdio.h>\n#include <sys/types.h>\n'
        source+='_Static_assert(sizeof(off_t)>=8,"large file offsets");\n'
        source+='_Static_assert(sizeof(((Session *)0)->sid)==8,"session ID width");\n'
        source+='_Static_assert(sizeof(((ResourceRef *)0)->path)==4097,"path capacity");\n'
        source+='int main(void) {\n'
        for key,macro in mapping.items():
            source+=f'printf("%s\\n", FSP_{macro});\n' if key=='magic' else f'printf("%llu\\n", (unsigned long long)FSP_{macro});\n'
        for code in P['errors']: source+=f'puts(fsp_code_name(FSP_{code}));\n'
        source+='puts(fsp_code_name((FspCode)999)); return 0; }\n'
        with tempfile.TemporaryDirectory() as temp:
            c=Path(temp)/'consumer.c'; exe=Path(temp)/'consumer'; c.write_text(source)
            subprocess.run(['cc','-std=c11','-D_FILE_OFFSET_BITS=64','-Wall','-Wextra','-Werror',
                            '-I'+str(ROOT/'server/include'),str(c),str(ROOT/'server/src/codes.c'),'-o',str(exe)],check=True,capture_output=True)
            actual=subprocess.check_output([str(exe)],text=True).splitlines()
        expected=[str(P[k]*1000 if k.endswith('_seconds') else P[k]) for k in mapping]+P['errors']+['IO_ERROR']
        self.assertEqual(actual,expected)


class MigrationContractTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:')
        self.db.execute('PRAGMA foreign_keys=ON')
        self.sql='\n'.join((ROOT/'server/schema'/n).read_text() for n in ['001_core.sql','002_acl_log.sql'])
        self.db.executescript('BEGIN IMMEDIATE;\n'+self.sql+'\nPRAGMA user_version=1;\nCOMMIT;')

    def tearDown(self): self.db.close()

    def user(self,name='alice'):
        return self.db.execute('INSERT INTO users(username,salt,password_hash,kdf_iterations,created_at) VALUES(?,?,?,?,?)',
                              (name,b's'*16,b'h'*32,600000,'2026-11-30T00:00:00Z')).lastrowid

    def root(self,uid):
        return self.db.execute("INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,NULL,'','dir',0,'now','now')",(uid,)).lastrowid

    def test_fresh_migrations_are_repeatable(self):
        self.db.executescript(self.sql)
        self.assertEqual(self.db.execute('PRAGMA user_version').fetchone()[0],1)
        self.assertEqual(self.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual({r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'")},
                         {'users','resources','acl','activity_log'})

    def test_unique_users_roots_and_parent_names(self):
        uid=self.user(); root=self.root(uid)
        with self.assertRaises(sqlite3.IntegrityError): self.user()
        with self.assertRaises(sqlite3.IntegrityError): self.root(uid)
        insert="INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,?,'docs','dir',0,'now','now')"
        self.db.execute(insert,(uid,root))
        with self.assertRaises(sqlite3.IntegrityError): self.db.execute(insert,(uid,root))

    def test_registration_root_failure_can_rollback_both(self):
        self.db.execute('BEGIN IMMEDIATE')
        uid=self.user(); self.root(uid)
        with self.assertRaises(sqlite3.IntegrityError): self.root(uid)
        self.db.rollback()
        self.assertEqual(self.db.execute('SELECT count(*) FROM users').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM resources').fetchone()[0],0)

    def test_foreign_keys_cascade_acl_and_nonreused_ids(self):
        uid=self.user(); bob=self.user('bob'); root=self.root(uid)
        insert="INSERT INTO resources(owner_id,parent_id,name,type,size,created_at,updated_at) VALUES(?,?,'docs','dir',0,'now','now')"
        node=self.db.execute(insert,(uid,root)).lastrowid
        self.db.execute('INSERT INTO acl VALUES(?,?,?)',(node,bob,'read'))
        with self.assertRaises(sqlite3.IntegrityError): self.db.execute('INSERT INTO acl VALUES(?,?,?)',(node,999,'read'))
        self.db.execute('DELETE FROM resources WHERE id=?',(node,))
        self.assertEqual(self.db.execute('SELECT count(*) FROM acl').fetchone()[0],0)
        new=self.db.execute(insert,(uid,root)).lastrowid
        self.assertGreater(new,node)

    def test_invalid_credentials_blob_metadata_and_acl_are_rejected(self):
        for name in ('AB','AlicE','bad-name','x'):
            with self.subTest(name=name),self.assertRaises(sqlite3.IntegrityError): self.user(name)
        uid=self.user(); root=self.root(uid); bob=self.user('bob')
        with self.assertRaises(sqlite3.IntegrityError): self.db.execute('INSERT INTO acl VALUES(?,?,?)',(root,bob,'inherit'))
        for blob,size,digest in [('bad',0,'0'*64),('a'*32,P['file_max']+1,'0'*64),('a'*32,0,None)]:
            with self.subTest(blob=blob,size=size),self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("INSERT INTO resources(owner_id,parent_id,name,type,blob_id,size,sha256,created_at,updated_at) VALUES(?,?,'f','file',?,?,?,'now','now')",(uid,root,blob,size,digest))


if __name__=='__main__': unittest.main()

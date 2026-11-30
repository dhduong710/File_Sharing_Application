"""Duc's M1 providers: real SQLite configuration, transaction ownership and paths."""
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import tempfile
import unittest

from client.errors import FspError
from support import ROOT, RunningServer


class DucM1ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='fsp-duc-provider-')
        cls.addClassCleanup(cls.build.cleanup)
        cls.peer = Path(cls.build.name) / 'provider'
        sources = sorted(str(p) for p in (ROOT/'server/src').glob('*.c') if p.name != 'main.c')
        subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + [
            '-std=c11', '-D_POSIX_C_SOURCE=200809L', '-D_FILE_OFFSET_BITS=64',
            '-Wall', '-Wextra', '-Werror', '-pthread',
            '-I'+str(ROOT/'server/include'), '-I'+str(ROOT/'build'),
            str(ROOT/'tests/fixtures/duc_m1_provider.c'), *sources,
            '-o', str(cls.peer), '-lsqlite3', '-lcrypto', '-lcjson', '-pthread',
        ], check=True, capture_output=True, text=True)

    def run_provider(self, mode):
        with tempfile.TemporaryDirectory(prefix='fsp-duc-data-') as directory:
            result = subprocess.run([str(self.peer), mode, directory],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_worker_db_settings_and_registration_transaction_ownership(self):
        self.run_provider('database')

    def test_resolve_parent_clears_outputs_after_failure(self):
        self.run_provider('parent')


class DucM1NamespaceTests(unittest.TestCase):
    def setUp(self):
        self.server = RunningServer().__enter__()
        self.addCleanup(self.server.__exit__, None, None, None)
        self.alice, self.alice_id = self.account('alice')
        self.bob, self.bob_id = self.account('bob')

    def account(self, name):
        conn = self.server.connection()
        self.addCleanup(conn.close)
        args = dict(username=name, password='m1-duc-test-password')
        uid = conn.request('REGISTER', args)['user_id']
        conn.request('LOGIN', args)
        return conn, uid

    def grant(self, resource_id, access):
        # M1 fixture: exercise read ACL consumers without depending on M2 ACL_SET.
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            db.execute('INSERT OR REPLACE INTO acl VALUES(?,?,?)',
                       (resource_id, self.bob_id, access))

    def error(self, conn, op, args, code):
        with self.assertRaises(FspError) as caught:
            conn.request(op, args)
        self.assertEqual(caught.exception.code, code)

    def test_list_filters_acl_before_cursor_and_preserves_wire_entry(self):
        parent = self.alice.request('MKDIR', dict(path='/docs'))['entry']
        for name in ('a', 'b', 'c', 'd'):
            entry = self.alice.request('MKDIR', dict(path='/docs/'+name))['entry']
            if name in ('a', 'c'):
                self.grant(entry['id'], 'none')
        self.grant(parent['id'], 'read')
        alias = f'/shared/alice/{parent["id"]}'
        first = self.bob.request('LIST', dict(path=alias, cursor=0, limit=1))
        second = self.bob.request('LIST', dict(path=alias, cursor=first['next_cursor'], limit=1))
        self.assertEqual([first['entries'][0]['name'], second['entries'][0]['name']], ['b', 'd'])
        self.assertEqual(first['next_cursor'], 1)
        self.assertIsNone(second['next_cursor'])
        for entry in first['entries'] + second['entries']:
            self.assertEqual(set(entry), {'id', 'name', 'path', 'type', 'size', 'owner', 'version', 'access'})
            self.assertEqual(entry['access'], 'read')
            self.assertTrue(entry['path'].startswith(alias+'/'))
        self.assertEqual(self.bob.request('LIST', dict(path=alias, cursor=100)),
                         dict(entries=[], next_cursor=None))

    def test_revoked_cwd_resets_to_personal_root_without_cross_user_effect(self):
        parent = self.alice.request('MKDIR', dict(path='/docs'))['entry']
        self.grant(parent['id'], 'read')
        alias = f'/shared/alice/{parent["id"]}'
        self.bob.request('CD', dict(path=alias))
        self.alice.request('CD', dict(path='/docs'))
        self.grant(parent['id'], 'none')
        self.assertEqual(self.bob.request('PWD', {}), {'cwd': '/'})
        self.assertEqual(self.alice.request('PWD', {}), {'cwd': '/docs'})
        self.error(self.bob, 'STAT', dict(path=alias), 'NOT_FOUND')
        self.assertEqual(self.bob.request('LIST', dict(path='/shared'))['entries'], [])

    def test_mkdir_utf8_byte_boundary_and_failed_cd_leave_state_intact(self):
        name = 'é'*127+'a'  # exactly 255 UTF-8 bytes
        entry = self.alice.request('MKDIR', dict(path='/'+name))['entry']
        self.assertEqual(entry['name'], name)
        self.error(self.alice, 'MKDIR', dict(path='/'+'é'*128), 'INVALID_PATH')
        self.alice.request('CD', dict(path='/'+name))
        self.error(self.alice, 'CD', dict(path='/missing'), 'NOT_FOUND')
        self.assertEqual(self.alice.request('PWD', {})['cwd'], '/'+name)
        self.assertEqual(self.alice.request('LIST', dict(path='.'))['entries'], [])
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(db.execute('SELECT count(*) FROM resources WHERE owner_id=?',
                                        (self.alice_id,)).fetchone()[0], 2)


class DucM1StorageSafetyTests(unittest.TestCase):
    def test_startup_rejects_symlinks_without_changing_external_target(self):
        for component in ('root', 'staging', 'blobs', 'app.db'):
            with self.subTest(component=component), tempfile.TemporaryDirectory(prefix='fsp-duc-link-') as directory:
                base = Path(directory)
                external = base/'external'
                external.mkdir()
                external_db = external/'app.db'
                with sqlite3.connect(external_db) as db:
                    db.execute('CREATE TABLE sentinel(value TEXT)')
                    db.execute("INSERT INTO sentinel VALUES('keep')")
                before = external_db.read_bytes()
                data = base/'data'
                if component == 'root':
                    data.symlink_to(external, target_is_directory=True)
                else:
                    data.mkdir()
                    target = external_db if component == 'app.db' else external
                    (data/component).symlink_to(target, target_is_directory=component != 'app.db')
                result = subprocess.run([str(ROOT/'build/fsp_server'), '--port', '0',
                                         '--data-dir', str(data)],
                                        capture_output=True, text=True, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn('READY', result.stdout)
                self.assertEqual(external_db.read_bytes(), before)
                self.assertEqual({p.name for p in external.iterdir()}, {'app.db'})


if __name__ == '__main__':
    unittest.main()

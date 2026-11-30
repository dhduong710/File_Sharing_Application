"""Duc's M2 file/directory mutation edge cases over real TCP."""
import sqlite3

import duc_support


class DucOperationTests(duc_support.DucResourceCase):
    def test_file_destination_trailing_slash_is_rejected_without_side_effects(self):
        original = self.upload('/source.bin')
        for op in ('COPY', 'MOVE', 'RENAME'):
            with self.subTest(op=op):
                self.error(self.alice, op, dict(src='/source.bin', dst='/target/',
                           expected_id=original.entry['id'], expected_version=original.entry['version']),
                           'INVALID_PATH')
                self.error(self.alice, 'STAT', dict(path='/target'), 'NOT_FOUND')
                self.assertEqual(self.alice.request('STAT', dict(path='/source.bin'))['sha256'], original.sha256)
        self.assertEqual(len(list((self.server.data_dir/'blobs').iterdir())), 1)

    def test_directory_destination_trailing_slash_and_identity_rules(self):
        entry = self.alice.request('MKDIR', dict(path='/tree/'))['entry']
        self.alice.request('MKDIR', dict(path='/tree/empty'))
        uploaded = self.upload('/tree/file')
        renamed = self.alice.request('RENAME', dict(src='/tree/', dst='/renamed/'))['entry']
        self.assertEqual(renamed['id'], entry['id'])
        self.assertEqual(renamed['version'], entry['version']+1)
        copied = self.alice.request('COPY', dict(src='/renamed/', dst='/copy/'))['entry']
        self.assertNotEqual(copied['id'], entry['id'])
        moved = self.alice.request('MOVE', dict(src='/copy/', dst='/renamed/nested/'))['entry']
        self.assertEqual(moved['id'], copied['id'])
        self.assertEqual(self.alice.request('STAT', dict(path='/renamed/nested/file'))['sha256'], uploaded.sha256)
        self.alice.request('DELETE', dict(path='/renamed/', recursive=True))
        with sqlite3.connect(self.server.data_dir/'app.db') as db:
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(db.execute('SELECT count(*) FROM resources WHERE parent_id IS NOT NULL').fetchone()[0], 0)
        self.assertEqual(list((self.server.data_dir/'blobs').iterdir()), [])

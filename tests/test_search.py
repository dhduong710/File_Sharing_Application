"""Duc's M2 literal filename search and authorized route selection."""
import duc_support


class DucSearchTests(duc_support.DucResourceCase):
    def test_literal_query_ascii_folding_and_non_ascii_exact_matching(self):
        self.alice.request('MKDIR', dict(path='/reports'))
        names = ['REPORT.txt', 'report_100%.txt', 'reportX100x.txt', 'Đức.txt', 'đức.txt']
        for name in names:
            self.upload('/reports/'+name, b'x')
        self.alice.request('MKDIR', dict(path='/reports/report-directory'))
        def search(query):
            return [e['name'] for e in self.alice.request('SEARCH', dict(query=query, base_path='/reports'))['entries']]
        self.assertEqual(search('_100%'), ['report_100%.txt'])
        self.assertEqual(search('Đức'), ['Đức.txt'])
        self.assertEqual(search('đức'), ['đức.txt'])
        self.assertEqual(search('report'), ['REPORT.txt', 'reportX100x.txt', 'report_100%.txt'])

    def test_shared_alias_dedup_precedes_pagination_and_guard_rejects_old_result(self):
        bob = self.account('bob')
        folder = self.alice.request('MKDIR', dict(path='/reports'))['entry']
        first = self.upload('/reports/a.txt', b'a').entry
        second = self.upload('/reports/b.txt', b'b').entry
        hidden = self.upload('/reports/c.txt', b'c').entry
        for path, access in [('/reports', 'read'), ('/reports/a.txt', 'read'), ('/reports/c.txt', 'none')]:
            self.alice.request('ACL_SET', dict(path=path, user='bob', access=access))
        results, cursor = [], 0
        while True:
            page = bob.request('SEARCH', dict(query='.txt', base_path='/', cursor=cursor, limit=1))
            results.extend(page['entries'])
            if page['next_cursor'] is None:
                break
            self.assertGreater(page['next_cursor'], cursor)
            cursor = page['next_cursor']
        self.assertEqual({e['id'] for e in results}, {first['id'], second['id']})
        self.assertEqual(len(results), 2)
        self.assertNotIn(hidden['id'], [e['id'] for e in results])
        chosen = next(e for e in results if e['id'] == first['id'])
        self.assertEqual(chosen['path'], min(f'/shared/alice/{folder["id"]}/a.txt', f'/shared/alice/{first["id"]}'))
        self.alice.request('ACL_SET', dict(path='/reports/a.txt', user='bob', access='read_write'))
        self.error(bob, 'DOWNLOAD_INIT', dict(path=chosen['path'], expected_id=chosen['id'],
                   expected_version=chosen['version']), 'STALE_RESOURCE')
        self.assertEqual(bob.request('PING', {}), {})

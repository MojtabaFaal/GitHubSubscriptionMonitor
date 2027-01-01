import json
import unittest
from unittest.mock import patch
import monitor_core as m

class DateFallbackTests(unittest.TestCase):
    def test_two_reported_paths(self):
        for url in ('https://raw.githubusercontent.com/cbusifabcap/daily_free_vpn/main/Z.txt', 'https://raw.githubusercontent.com/ALIILAPRO/v2rayNG-Config/main/sub.txt'):
            info = m.resolve_github_url(url)
            stamp = '2026-12-31T10:00:00Z'
            with patch.object(m, '_github_file_updated_at_rest', return_value=(None,'rate limit')), patch.object(m, '_request_bytes', return_value=(json.dumps({'oid':'a'*40,'date':stamp}).encode(), {})) as req:
                self.assertEqual(m._github_file_updated_at(info, timeout=3),(stamp,None))
                self.assertTrue(req.call_args.args[0].endswith('/latest-commit/main/'+info.path))
    def test_history_requires_path(self):
        info=m.resolve_github_url('https://raw.githubusercontent.com/a/b/main/sub.txt')
        stamp='2026-12-31T10:00:00Z'
        for path in ('sub.txt','other.txt',None):
            doc={'payload':{'path':path,'commitGroups':[{'commits':[{'committedDate':stamp}]}]}}
            html='<script type="application/json" data-target="react-app.embeddedData">'+json.dumps(doc)+'</script>'
            with patch.object(m,'_github_file_updated_at_rest',return_value=(None,'rate limit')),patch.object(m,'_request_bytes',side_effect=[(b'{}',{}),(html.encode(),{})]):
                self.assertEqual(m._github_file_updated_at(info,timeout=3)[0],stamp if path=='sub.txt' else None)
    def test_rest_success_no_web(self):
        info=m.resolve_github_url('https://raw.githubusercontent.com/a/b/main/sub.txt')
        with patch.object(m,'_github_file_updated_at_rest',return_value=('2026-12-31T10:00:00Z',None)),patch.object(m,'_request_bytes') as req:
            self.assertIsNotNone(m._github_file_updated_at(info,timeout=3)[0]);req.assert_not_called()

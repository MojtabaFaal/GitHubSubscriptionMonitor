import unittest
from unittest.mock import Mock
from GitHubSubscriptionMonitor import GitHubSubscriptionMonitor, display_paragraph, tr

class RTLDisplayTests(unittest.TestCase):
    def test_mixed_paragraph(self):
        for value in ('دریافت از: GitHub RAW', 'دریافت از: jsDelivr', 'محدودیت دریافت RAW (HTTP 429)', 'خروجی کل جدول نتایج به JSON'):
            self.assertEqual(display_paragraph(value, 'fa'), '\u202b\u200f'+value+'\u200f\u202c')
            self.assertEqual(display_paragraph(value, 'en'), value)
    def test_no_isolates_or_nested_controls(self):
        self.assertEqual(display_paragraph('دریافت از: \u2066RAW\u2069', 'fa'), display_paragraph('دریافت از: RAW', 'fa'))
        self.assertEqual(display_paragraph('', 'fa'), '')
    def test_native_export_menu(self):
        app, api, callback = Mock(), Mock(), Mock()
        api.TrackPopupMenuEx.return_value = 2
        entries = [('separator', None, None), ('command', 'export_pdf', callback)]
        self.assertTrue(GitHubSubscriptionMonitor._windows_rtl_popup(app, 100, 150, api, menu_entries=entries))
        self.assertEqual(api.AppendMenuW.call_args_list[1].args[3], display_paragraph(tr('fa', 'export_pdf'), 'fa'))
        self.assertEqual(api.TrackPopupMenuEx.call_args.args[1] & 0x8008, 0x8008)
        callback.assert_called_once()
    def test_native_check_menu(self):
        app, api, callback = Mock(), Mock(), Mock()
        app.gridlines_var.get.return_value = True
        api.TrackPopupMenuEx.return_value = 1
        GitHubSubscriptionMonitor._windows_rtl_popup(app, 100, 150, api, menu_entries=[('check','gridlines',callback)])
        self.assertEqual(api.AppendMenuW.call_args.args[1], 8)
        app.gridlines_var.set.assert_called_once_with(False)
        callback.assert_called_once()

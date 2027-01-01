"""Check visible rows, TXT persistence and the manual entry dialog offline."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
import GitHubSubscriptionMonitor as ui
from test_performance import App, headless, pump


class ManualChecks(unittest.TestCase):
    def test_reset_then_delayed_dates_and_txt_order(self):
        a = headless(3, 3)
        a.sort_key, a.sort_reverse = 'owner', False
        a._sort_records = lambda: App._sort_records(a)
        a._filtered_records = lambda: list(a.records)
        a.tree, a.summary_label = Mock(), Mock()
        a.tree.get_children.return_value = ()
        a.tree.selection.return_value = ()
        a._table_rendered_once = False
        a.table_selection_ids = set()
        a.active_iid = a.table_selection_anchor_id = None
        a._refresh_empty_state, a._schedule_table_gridlines = Mock(), Mock()
        a._render_table = lambda: App._render_table(a)
        a._save_settings = Mock()
        a._save_data = lambda: App._save_data(a)
        a.column_titles = {}
        for r in a.records:
            r.update(updated_at="2024-01-01T00:00:00Z", last_checked="2024-01-02T00:00:00Z",
                     line_count=87, file_size_bytes=222, format="normal", description="old")
        release = Event()
        dates = Event()
        def raw(url, **kw):
            release.wait(4)
            if url.endswith("2.txt"):
                raise TimeoutError("The read operation timed out")
            return b"ss://example", {}
        def date(info, **kw):
            dates.wait(4)
            return ("2026-12-01T00:00:00Z" if info.path == "1.txt" else "2025-01-01T00:00:00Z"), None
        with TemporaryDirectory() as tmp, patch.object(ui,"STATE_PATH",Path(tmp)/"state.json"), \
                patch("monitor_core._request_bytes",side_effect=raw), patch.object(ui,"_github_file_updated_at",side_effect=date):
            a.document_path=Path(tmp)/"links.txt"
            try:
                App.check_all(a)
                self.assertEqual(a.tree.insert.call_count,3)
                for call in a.tree.insert.call_args_list:
                    self.assertEqual(call.kwargs["values"][7:], ("",)*5)
                    self.assertTrue(call.kwargs["values"][6])
                self.assertEqual(App._export_snapshot(a)[2][0]["description"],"")
                release.set()
                pump(a)
                self.assertTrue(a.metadata_running)
                self.assertIsNone(a.record_by_id["2"]["file_size_bytes"])
                self.assertIsNone(a.record_by_id["2"]["line_count"])
                self.assertIsNone(a.record_by_id["2"]["updated_at"])
                self.assertEqual(a.record_by_id["0"]["line_count"],1)
            finally:
                release.set()
                dates.set()
            pump(a,dates=True)
            self.assertEqual([r["id"] for r in a.records],["1","0","2"])
            self.assertEqual(a.document_path.read_text(encoding="utf-8-sig").splitlines(),
                             [r["raw_url"] for r in a.records])
            self.assertEqual(a.check_updated,2)

    def test_manual_input_and_shortcuts(self):
        for lang in ("fa","en"):
            with self.subTest(lang=lang), ExitStack() as stack:
                a=headless(0,1)
                a.language=lang
                a.colors={"field":"white","fg":"black"}
                a._center_dialog=a._set_dialog_icon=Mock()
                a.document_path=Path("unused.txt")
                a._record_from_input=lambda *args,**kw: App._record_from_input(a,*args,**kw)
                a.add_links=lambda urls: App.add_links(a,urls)
                a.check_all=Mock()
                widgets={key:stack.enter_context(patch.object(module,key)) for module,keys in
                         [(ui.tk,("Text","Toplevel","Menu")),(ui.ttk,("Frame","Scrollbar","Button","Label"))] for key in keys}
                box=widgets["Text"].return_value
                box.get.return_value="https://github.com/a/b/blob/main/x.txt\n\nhttps://raw.githubusercontent.com/a/b/main/y.txt\nhttps://raw.githubusercontent.com/a/b/main/x.txt"
                App.open_add_dialog(a)
                self.assertGreater(widgets["Text"].call_args.kwargs["height"],1)
                widgets["Toplevel"].return_value.after_idle.assert_called_with(box.focus_set)
                commands=widgets["Menu"].return_value.add_command.call_args_list
                for index,action in [(1,"<<Copy>>"),(2,"<<Paste>>")]:
                    commands[index].kwargs["command"]()
                    box.event_generate.assert_called_with(action)
                self.assertFalse(a.records)
                ok=widgets["Button"].call_args_list[0].kwargs
                self.assertEqual(ok["text"], ui.tr(lang,"ok"))
                ok["command"]()
                self.assertEqual([r["raw_url"] for r in a.records],
                                 ["https://raw.githubusercontent.com/a/b/main/"+file for file in ("x.txt","y.txt")])

    def test_file_commands(self):
        self.assertEqual(ui.tr("fa","manual_links"),"ورود دستی لینک‌ها")
        self.assertTrue(callable(App.open_file))
        self.assertTrue(callable(App.import_clipboard))
        self.assertFalse(hasattr(App,"import_"+"file"))

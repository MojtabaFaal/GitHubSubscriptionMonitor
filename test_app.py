import datetime as dt
import unittest
from types import SimpleNamespace

from GitHubSubscriptionMonitor import (
    APP_VERSION,
    APP_REPOSITORY,
    GitHubSubscriptionMonitor,
    DEFAULT_SETTINGS,
    APP_NAME,
    format_file_size,
    tr,
)


class ApplicationHelperTests(unittest.TestCase):
    def test_application_version_remains_1_0(self):
        self.assertEqual(APP_VERSION, "1.0")

    def test_version_tuple_comparison(self):
        self.assertGreater(
            GitHubSubscriptionMonitor._version_tuple("1.10.0"),
            GitHubSubscriptionMonitor._version_tuple("1.9.9"),
        )
        self.assertEqual(GitHubSubscriptionMonitor._version_tuple("1.0"), (1, 0, 0, 0))

    def test_release_url_must_belong_to_official_repository(self):
        good = f"https://github.com/{APP_REPOSITORY}/releases/tag/v1.1"
        self.assertEqual(GitHubSubscriptionMonitor._safe_release_url(good), good)
        with self.assertRaises(ValueError):
            GitHubSubscriptionMonitor._safe_release_url("https://example.com/releases/tag/v1.1")
        with self.assertRaises(ValueError):
            GitHubSubscriptionMonitor._safe_release_url("https://github.com/other/project/releases/tag/v1.1")

    def test_release_asset_selection_and_checksum(self):
        release = {
            "_normalized_version": "1.1",
            "assets": [
                {"name": "GitHubSubscriptionMonitor_1.1.exe", "browser_download_url":
                 f"https://github.com/{APP_REPOSITORY}/releases/download/v1.1/GitHubSubscriptionMonitor_1.1.exe"},
                {"name": "GitHubSubscriptionMonitor_1.1.exe.sha256.txt", "browser_download_url":
                 f"https://github.com/{APP_REPOSITORY}/releases/download/v1.1/GitHubSubscriptionMonitor_1.1.exe.sha256.txt"},
                {"name": "source.zip", "browser_download_url": "https://example.com/source.zip"},
            ],
        }
        exe, checksum = GitHubSubscriptionMonitor._find_release_assets(release)
        self.assertEqual(exe["name"], "GitHubSubscriptionMonitor_1.1.exe")
        self.assertEqual(checksum["name"], "GitHubSubscriptionMonitor_1.1.exe.sha256.txt")
        self.assertEqual(
            GitHubSubscriptionMonitor._safe_asset_url(exe),
            exe["browser_download_url"],
        )
        digest = "a" * 64
        self.assertEqual(
            GitHubSubscriptionMonitor._parse_release_checksum(
                digest + "  GitHubSubscriptionMonitor_1.1.exe\n",
                "GitHubSubscriptionMonitor_1.1.exe",
            ), digest,
        )
        with self.assertRaises(ValueError):
            GitHubSubscriptionMonitor._parse_release_checksum(
                digest + "  other.exe\n", "GitHubSubscriptionMonitor_1.1.exe"
            )

    def test_internet_settings_match_reference_defaults(self):
        self.assertEqual(DEFAULT_SETTINGS["internet_concurrency"], 20)
        self.assertEqual(DEFAULT_SETTINGS["internet_window_percent"], 80)
        self.assertEqual(DEFAULT_SETTINGS["update_interval_minutes"], 360)

    def test_alternate_cdns_are_enabled_by_default_and_localized(self):
        self.assertTrue(DEFAULT_SETTINGS["use_alternate_cdns"])
        self.assertIn("CDN", tr("fa", "alternate_cdns"))
        self.assertIn("CDN", tr("en", "alternate_cdns"))

    def test_help_menu_keyboard_shortcut_item_is_localized(self):
        self.assertEqual(tr("fa", "shortcuts"), "کلیدهای میانبر")
        self.assertEqual(tr("en", "shortcuts"), "Keyboard shortcuts")
        self.assertTrue(tr("fa", "shortcut_submit_dialog"))
        self.assertTrue(tr("en", "shortcut_submit_dialog"))

    def test_persian_context_menu_shortcuts_do_not_contain_visible_isolate_controls(self):
        app = object.__new__(GitHubSubscriptionMonitor)
        app.language = "fa"
        label = app._context_menu_label("context_test_row", "Ctrl+Shift+R")
        self.assertIn("Ctrl+Shift+R", label)
        self.assertIn(tr("fa", "context_test_row"), label)
        self.assertNotIn("\u2066", label)
        self.assertNotIn("\u2069", label)
        self.assertTrue(label.startswith("\u200f"))

    def test_english_context_menu_shortcuts_are_plain_text(self):
        app = object.__new__(GitHubSubscriptionMonitor)
        app.language = "en"
        label = app._context_menu_label("context_test_row", "Ctrl+Shift+R")
        self.assertEqual(label, "Ctrl+Shift+R   " + tr("en", "context_test_row"))
        self.assertNotIn("\u2066", label)
        self.assertNotIn("\u2069", label)

    def test_shortcut_dialog_line_uses_no_unicode_isolate_controls(self):
        description = tr("fa", "shortcut_select_all")
        label = GitHubSubscriptionMonitor._format_shortcut_label(
            "Ctrl+A", description, True, separator="   —   "
        )
        self.assertIn("Ctrl+A", label)
        self.assertIn(description, label)
        self.assertNotIn("\u2066", label)
        self.assertNotIn("\u2069", label)
        self.assertTrue(label.startswith("\u200f"))

    def test_startup_with_saved_rows_does_not_start_a_check(self):
        calls = []
        app = object.__new__(GitHubSubscriptionMonitor)
        app.records = [{"id": "saved-row"}]
        app.settings = {"auto_update": False}
        app._show_update_install_error_notice = lambda: calls.append("update_notice")
        app.check_internet = lambda **kwargs: calls.append("check_internet")
        app._schedule_internet_probe = lambda: calls.append("internet_schedule")
        app._schedule_next_check = lambda: calls.append("check_schedule")
        app._schedule_update_check = lambda _delay: calls.append("update_schedule")
        app._process_queue = lambda: calls.append("process_queue")
        app.check_all = lambda **kwargs: calls.append("check_all")

        GitHubSubscriptionMonitor._startup_tasks(app)

        self.assertNotIn("check_all", calls)
        self.assertIn("check_schedule", calls)
        self.assertNotIn("check_internet", calls)
        self.assertNotIn("internet_schedule", calls)

    def test_file_size_formatting_in_both_languages(self):
        self.assertEqual(format_file_size(0, "en"), "0 B")
        self.assertEqual(format_file_size(1536, "en"), "1.50 KB")
        self.assertIn("KB", format_file_size(1536, "fa"))
        self.assertIn("۱", format_file_size(1536, "fa"))
        self.assertEqual(format_file_size(None, "en"), "—")

    def test_version_is_not_changed(self):
        self.assertEqual(APP_VERSION, "1.0")

    def test_about_application_name_follows_selected_language(self):
        self.assertEqual(tr("fa", "window_title"), "پایشگر اشتراک‌های گیت‌هاب")
        self.assertEqual(tr("en", "window_title"), APP_NAME)

    def test_schedule_date_parsing_in_persian_and_english(self):
        app = object.__new__(GitHubSubscriptionMonitor)
        app.language = "fa"
        self.assertEqual(app._parse_schedule_date("۱۴۰۵/۰۹/۲۷"), dt.date(2026, 12, 18))
        self.assertEqual(app._format_schedule_date(dt.date(2026, 12, 18)), "۱۴۰۵/۰۹/۲۷")
        app.language = "en"
        self.assertEqual(app._parse_schedule_date("2026-12-18"), dt.date(2026, 12, 18))
        self.assertEqual(app._format_schedule_date(dt.date(2026, 12, 18)), "2026-12-18")

    def test_description_reports_actual_raw_provider_even_when_github_api_is_rate_limited(self):
        app = SimpleNamespace(language="fa")
        record = {
            "last_checked": "2026-12-20T10:00:00+00:00",
            "line_count": 12, "file_size_bytes": 2048, "format": "normal",
            "raw_source_name": "jsDelivr",
            "metadata_error": "GitHub API rate limit; retry in about 300 seconds",
            "content_error": None,
        }
        description = GitHubSubscriptionMonitor._record_description(app, record)
        self.assertIn("jsDelivr", description)
        self.assertEqual(description, "دریافت از: jsDelivr")
        self.assertNotEqual(description, tr("fa", "api_rate_error"))

    def test_raw_only_status_in_both_languages(self):
        for lang, prefix in [("fa","دریافت از: "),("en","Fetched from: ")]:
            for source in ("GitHub RAW","GitHack","Statically","jsDelivr","GitHack Gist"):
                for error in (None, "HTTP Error 403: rate limit exceeded", "retry in about 2158 seconds"):
                    record = dict(last_checked="now",line_count=0,raw_source_name=source,metadata_error=error)
                    show = GitHubSubscriptionMonitor._record_description
                    self.assertEqual(show(SimpleNamespace(language=lang),record),prefix+source)
                    record["content_error"] = "HTTP 404"
                    self.assertEqual(show(SimpleNamespace(language=lang),record),tr(lang,"file_missing_error"))

    def test_native_rtl_popup(self):
        from unittest.mock import Mock
        app, api = Mock(), Mock()
        app._popup_entries = [("context_test_row", "Ctrl+Shift+R", app.run), None]
        api.TrackPopupMenuEx.return_value = 1
        self.assertTrue(GitHubSubscriptionMonitor._windows_rtl_popup(app,100,150,api))
        self.assertTrue(api.TrackPopupMenuEx.call_args.args[1] & 0x8000)
        self.assertEqual(api.AppendMenuW.call_args_list[0].args[3], "\u200fتست این سطر\t\u200eCtrl+Shift+R")
        app.run.assert_called_once()
        api.DestroyMenu.assert_called_once()

    def test_description_reports_github_raw_when_direct_fetch_succeeds(self):
        app = SimpleNamespace(language="en")
        record = {
            "last_checked": "2026-12-20T10:00:00+00:00",
            "line_count": 12, "file_size_bytes": 2048, "format": "normal",
            "raw_source_name": "GitHub RAW", "updated_at": "2026-12-20T09:00:00Z",
            "content_error": None, "metadata_error": None,
        }
        self.assertEqual(
            GitHubSubscriptionMonitor._record_description(app, record),
            "Fetched from: GitHub RAW",
        )

    def test_description_reports_actual_alternate_cdn_provider(self):
        app = SimpleNamespace(language="en")
        record = {
            "last_checked": "2026-12-20T10:00:00+00:00",
            "line_count": 12, "file_size_bytes": 2048, "format": "normal",
            "raw_source_name": "Statically", "updated_at": "2026-12-20T09:00:00Z",
            "content_error": None, "metadata_error": None,
        }
        self.assertEqual(
            GitHubSubscriptionMonitor._record_description(app, record),
            "Fetched from: Statically",
        )

    def test_table_link_cells_open_the_correct_github_destinations(self):
        record = {
            "link_info": {"kind": "repository", "owner": "MojtabaFaal", "repo": "GitHubSubscriptionMonitor"},
            "owner": "MojtabaFaal",
            "repository": "GitHubSubscriptionMonitor",
            "page_url": "https://github.com/MojtabaFaal/GitHubSubscriptionMonitor/blob/main/subscriptions.txt",
            "raw_url": "https://raw.githubusercontent.com/MojtabaFaal/GitHubSubscriptionMonitor/main/subscriptions.txt",
        }
        link_for = GitHubSubscriptionMonitor._link_url_for_cell
        self.assertEqual(link_for(record, "owner"), "https://github.com/MojtabaFaal")
        self.assertEqual(link_for(record, "repository"), "https://github.com/MojtabaFaal/GitHubSubscriptionMonitor")
        self.assertEqual(link_for(record, "filename"), record["page_url"])
        self.assertEqual(link_for(record, "raw"), record["raw_url"])
        self.assertEqual(link_for(record, "description"), "")

    def test_gist_repository_cell_opens_the_gist_page(self):
        record = {
            "link_info": {"kind": "gist", "owner": "example", "gist_id": "0123456789abcdef"},
            "owner": "example", "repository": "Gist 0123456789abcdef",
        }
        self.assertEqual(
            GitHubSubscriptionMonitor._link_url_for_cell(record, "repository"),
            "https://gist.github.com/example/0123456789abcdef",
        )

    def test_export_values_use_twelve_columns_and_no_github_page_column(self):
        values = GitHubSubscriptionMonitor._export_values({
            "no": 1, "selected": True, "owner": "example", "repository": "project",
            "filename": "sub.txt", "raw_url": "https://raw.example/sub.txt",
            "format": "Normal", "updated_at": "2026-12-18", "age": "today",
            "line_count": 20, "file_size": "1 KB", "description": "OK",
        })
        self.assertEqual(len(values), 12)
        self.assertEqual(values[2:6], ["example", "project", "sub.txt", "https://raw.example/sub.txt"])
        self.assertNotIn("https://github.com/example/project", values)

    def test_tray_restore_reapplies_the_configured_main_window_size(self):
        class RestoreStub:
            closing = False
            calls = []
            window_hidden = True
            def deiconify(self): self.calls.append("deiconify")
            def state(self, value): self.calls.append(("state", value))
            def update_idletasks(self): self.calls.append("update_idletasks")
            def _set_initial_geometry(self): self.calls.append("apply_current_percentage")
            def lift(self): self.calls.append("lift")
            def focus_force(self): self.calls.append("focus_force")
        app = RestoreStub()
        GitHubSubscriptionMonitor._restore_from_tray(app)
        self.assertIn("apply_current_percentage", app.calls)
        self.assertFalse(app.window_hidden)
        self.assertLess(app.calls.index("deiconify"), app.calls.index("apply_current_percentage"))


class _SelectionTreeStub:
    """Small Treeview substitute for checking selection/checkbox coupling."""

    def __init__(self, selected=()):
        self.selected = set(selected)
        self.cells = {}
        self.focused = None

    def selection(self):
        return tuple(self.selected)

    def focus(self, iid=None):
        if iid is not None:
            self.focused = iid
        return self.focused

    def selection_set(self, *iids):
        self.selected = set(iids)

    def selection_add(self, *iids):
        self.selected.update(iids)

    def selection_remove(self, *iids):
        self.selected.difference_update(iids)

    def exists(self, iid):
        return iid in self.cells

    def get_children(self, _parent=""):
        return tuple(self.cells)

    def see(self, _iid):
        return None

    def set(self, iid, column, value):
        self.cells.setdefault(iid, {})[column] = value


class SelectionCheckboxSynchronizationTests(unittest.TestCase):
    def make_app(self, selected=()):
        app = object.__new__(GitHubSubscriptionMonitor)
        app.records = [
            {"id": "row-a", "selected": False},
            {"id": "row-b", "selected": False},
            {"id": "row-c", "selected": False},
        ]
        app.record_by_id = {row["id"]: row for row in app.records}
        app.tree = _SelectionTreeStub(selected)
        app.table_selection_ids = set()
        app.active_iid = None
        app.table_selection_anchor_id = None
        app.sort_key = "updated_at"
        app.saved = False
        app._save_data = lambda: setattr(app, "saved", True)
        for row in app.records:
            app.tree.cells[row["id"]] = {"selected": "☐"}
        return app

    def test_every_highlighted_row_is_checked_including_multi_selection(self):
        app = self.make_app({"row-a", "row-c"})

        changed = GitHubSubscriptionMonitor._sync_checkbox_state_to_table_selection(app)

        self.assertTrue(changed)
        self.assertEqual([row["selected"] for row in app.records], [True, False, True])
        self.assertEqual(app.tree.cells["row-a"]["selected"], "☑")
        self.assertEqual(app.tree.cells["row-b"]["selected"], "☐")
        self.assertEqual(app.tree.cells["row-c"]["selected"], "☑")
        self.assertEqual([row["id"] for row in app._selected_records_for_actions()], ["row-a", "row-c"])
        self.assertTrue(app.saved)

    def test_deselected_rows_are_unchecked(self):
        app = self.make_app({"row-a", "row-b"})
        GitHubSubscriptionMonitor._sync_checkbox_state_to_table_selection(app)
        app.saved = False

        app.tree.selected.remove("row-a")
        changed = GitHubSubscriptionMonitor._sync_checkbox_state_to_table_selection(app)

        self.assertTrue(changed)
        self.assertFalse(app.record_by_id["row-a"]["selected"])
        self.assertTrue(app.record_by_id["row-b"]["selected"])
        self.assertEqual(app.tree.cells["row-a"]["selected"], "☐")
        self.assertEqual(app.tree.cells["row-b"]["selected"], "☑")
        self.assertTrue(app.saved)

    def test_ctrl_a_shortcut_selects_all_visible_rows_and_checks_them(self):
        app = self.make_app()

        result = GitHubSubscriptionMonitor._shortcut_select_all(app)

        self.assertEqual(result, "break")
        self.assertEqual(set(app.tree.selection()), {"row-a", "row-b", "row-c"})
        self.assertTrue(all(row["selected"] for row in app.records))
        self.assertTrue(app.saved)

    def test_unselected_focused_row_does_not_count_as_checked(self):
        app = self.make_app()
        app.tree.focused = "row-b"

        GitHubSubscriptionMonitor._sync_checkbox_state_to_table_selection(app)

        self.assertEqual(app.active_iid, "row-b")
        self.assertFalse(any(row["selected"] for row in app.records))
        self.assertEqual(app._selected_records_for_actions(), [])

    def test_shift_range_uses_application_anchor(self):
        app = self.make_app({"row-a"})
        app.table_selection_anchor_id = "row-a"

        changed = GitHubSubscriptionMonitor._extend_tree_selection_from_anchor(app, "row-c")

        self.assertTrue(changed)
        self.assertEqual(app.tree.selected, {"row-a", "row-b", "row-c"})
        self.assertEqual([row["selected"] for row in app.records], [True, True, True])
        self.assertEqual(app.tree.focused, "row-c")

    def test_control_shift_range_adds_without_clearing_existing_selection(self):
        app = self.make_app({"row-a"})
        app.table_selection_anchor_id = "row-b"
        app.tree.selected = {"row-a", "row-b"}

        changed = GitHubSubscriptionMonitor._extend_tree_selection_from_anchor(app, "row-c", additive=True)

        self.assertTrue(changed)
        self.assertEqual(app.tree.selected, {"row-a", "row-b", "row-c"})
        self.assertTrue(all(row["selected"] for row in app.records))

    def test_keyboard_shift_down_uses_stable_anchor_and_checks_range(self):
        app = self.make_app({"row-a"})
        app.table_selection_anchor_id = "row-a"
        app.tree.focused = "row-a"

        result = GitHubSubscriptionMonitor._tree_key_selection(
            app, SimpleNamespace(state=0x0001, keysym="Down")
        )

        self.assertEqual(result, "break")
        self.assertEqual(app.tree.selected, {"row-a", "row-b"})
        self.assertTrue(app.record_by_id["row-a"]["selected"])
        self.assertTrue(app.record_by_id["row-b"]["selected"])
        self.assertEqual(app.tree.focused, "row-b")


if __name__ == "__main__":
    unittest.main(verbosity=2)

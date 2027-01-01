"""Offline regression tests using the real desktop check coordinator."""
import dataclasses
import queue
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import monitor_core as core
from GitHubSubscriptionMonitor import GitHubSubscriptionMonitor as App


def headless(count, workers):
    app = SimpleNamespace(language="fa", check_running=False, metadata_running=False,
        results_dirty=False, check_stop_event=threading.Event(), event_queue=queue.Queue(),
        settings={"concurrency": workers}, records=[], closing=False, queue_after_id=None,
        internet_probe_pending=False, update_pending=False, internet_test_running=False,
        update_download_in_progress=False)
    for key in ("progress", "check_button", "stop_button", "_set_status", "_render_table",
                "_save_data", "_sort_records", "_schedule_next_check", "after", "after_cancel"):
        setattr(app, key, Mock())
    app._record_description = lambda r: App._record_description(app, r)
    app._process_queue = lambda: App._process_queue(app)
    for i in range(count):
        info = core.resolve_github_url(f"https://raw.githubusercontent.com/example/project/main/{i}.txt")
        app.records.append(dict(id=str(i), link_info=dataclasses.asdict(info), raw_url=info.raw_url))
    app.record_by_id = {r["id"]: r for r in app.records}
    return app


def pump(app, dates=False):
    limit = time.monotonic() + 8
    while app.check_running or (dates and app.metadata_running):
        time.sleep(.01)
        app._process_queue()
        if time.monotonic() > limit:
            raise AssertionError("check timed out")


class SpeedTests(unittest.TestCase):
    def test_357_raw_files_finish_while_commit_is_blocked(self):
        gate, started = threading.Event(), threading.Event()
        def slow(*a, **kw):
            started.set()
            gate.wait(10)
            return "2026-03-01T00:00:00Z", None
        app = headless(357, 20)
        with patch("monitor_core._request_bytes", return_value=(b"ss://example\n", {})), \
             patch("GitHubSubscriptionMonitor._github_file_updated_at", side_effect=slow):
            try:
                App.check_all(app)
                pump(app)
                self.assertTrue(started.wait(1))
                self.assertTrue(app.metadata_running)
                self.assertEqual(app.check_done, 357)
                self.assertEqual(app.check_failed, 0)
                self.assertLess(app._save_data.call_count, 20)
                self.assertTrue(all(r["line_count"] == 1 for r in app.records))
            finally:
                gate.set()
            pump(app, dates=True)
            self.assertTrue(all(r["metadata_source"] == "commit" for r in app.records))

    def test_stop_and_recheck_ignore_previous_dates(self):
        app = headless(3, 2)
        with patch("monitor_core._request_bytes", return_value=(b"ss://example", {})), \
             patch("GitHubSubscriptionMonitor._github_file_updated_at", return_value=(None,"403")):
            App.check_all(app)
            old = app.check_stop_event
            if app.check_running or app.metadata_running:
                App.stop_check(app)
            pump(app, dates=True)
            App.check_all(app)
            pump(app, dates=True)
            app.event_queue.put(("date", "0", (old, "2026-01-01T00:00:00Z", None, None)))
            app._process_queue()
            self.assertIsNone(app.records[0].get("updated_at"))
            self.assertEqual(app.check_failed, 0)
            self.assertTrue(all(r["description"] == "دریافت از: GitHub RAW" for r in app.records))

    def test_unchanged_commit_avoids_lookup(self):
        app = headless(1, 1)
        app.records[0].update(etag="x", line_count=12, format="normal", file_size_bytes=999,
                              updated_at="2026-01-01T00:00:00Z", metadata_source="commit")
        with patch("monitor_core._request_raw_with_etag",return_value=(None,{},True)), \
             patch("GitHubSubscriptionMonitor._github_file_updated_at") as lookup:
            App.check_all(app)
            pump(app, dates=True)
            lookup.assert_not_called()
            self.assertEqual(app.records[0]["line_count"],12)

    def test_each_provider_has_full_socket_timeout(self):
        info = core.resolve_github_url("https://github.com/example/repo/blob/main/a.txt")
        with patch("monitor_core._request_raw_with_etag",side_effect=TimeoutError()) as req:
            result = core.inspect_link(info, timeout=20, defer_metadata=True)
            self.assertTrue(result["content_error"])
            self.assertEqual(req.call_count, 4)
            self.assertEqual([call.kwargs["timeout"] for call in req.call_args_list], [20]*4)

    def test_saved_read_timeout_message(self):
        error = ("GitHub RAW network error: The read operation timed out; all alternate CDN sources "
                 "failed (jsDelivr: The read operation timed out; GitHack: The read operation timed out)")
        for lang, expected in [("fa","مهلت خواندن پاسخ GitHub RAW تمام شد"), ("en","GitHub RAW read timed out")]:
            self.assertEqual(App._record_description(SimpleNamespace(language=lang),
                {"content_error":error}), expected)

    def test_final_mirror_can_recover_after_slow_reads(self):
        info = core.resolve_github_url("https://raw.githubusercontent.com/sevcator/5ubscrpt10n/main/mini/m1n1-5ub-38.txt")
        responses = [TimeoutError("The read operation timed out") for _ in range(3)]
        responses.append((b"ss://example", {}, False))
        with patch("monitor_core._request_raw_with_etag", side_effect=responses), patch("monitor_core.time.monotonic", side_effect=range(0, 1000, 25)):
            result = core.inspect_link(info, timeout=20, defer_metadata=True)
        self.assertEqual(result["raw_source_name"], "Statically")
        self.assertIsNone(result["content_error"])

    def test_cancel_skips_remaining_providers(self):
        info = core.resolve_github_url("https://github.com/example/project/blob/main/a.txt")
        stop = threading.Event()
        def slow(*args, **kwargs):
            stop.set()
            raise TimeoutError("The read operation timed out")
        with patch("monitor_core._request_raw_with_etag", side_effect=slow) as req:
            core.inspect_link(info, defer_metadata=True, cancel_event=stop)
        req.assert_called_once()

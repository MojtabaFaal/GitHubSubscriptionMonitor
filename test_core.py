import base64
import datetime as dt
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from unittest.mock import patch

import monitor_core
from monitor_core import (
    LinkError, count_text_lines, detect_subscription_format, extract_github_urls,
    format_relative_age, format_timestamp, gregorian_to_jalali, is_newer,
    resolve_github_url, serialize_raw_link_list, inspect_link, jalali_to_gregorian,
    alternate_raw_sources, GitHubAPIRateLimitCooldownError,
)


class SubscriptionCoreTests(unittest.TestCase):
    def test_blob_to_raw(self):
        info = resolve_github_url("https://github.com/example/project/blob/main/config/sub.txt")
        self.assertEqual(info.raw_url, "https://raw.githubusercontent.com/example/project/main/config/sub.txt")
        self.assertEqual(info.page_url, "https://github.com/example/project/blob/main/config/sub.txt")
        self.assertEqual(info.path, "config/sub.txt")

    def test_raw_to_page(self):
        info = resolve_github_url("https://raw.githubusercontent.com/example/project/main/sub.txt")
        self.assertEqual(info.page_url, "https://github.com/example/project/blob/main/sub.txt")
        self.assertEqual(info.raw_url, "https://raw.githubusercontent.com/example/project/main/sub.txt")

    def test_explicit_refs_heads_link(self):
        info = resolve_github_url("https://github.com/example/project/blob/refs/heads/main/config/sub.txt")
        self.assertEqual(info.ref, "main")
        self.assertEqual(info.path, "config/sub.txt")
        self.assertEqual(info.raw_url, "https://raw.githubusercontent.com/example/project/main/config/sub.txt")

    def test_explicit_refs_tags_raw_link(self):
        info = resolve_github_url("https://raw.githubusercontent.com/example/project/refs/tags/v1.2.0/config/sub.txt")
        self.assertEqual(info.ref, "v1.2.0")
        self.assertEqual(info.path, "config/sub.txt")
        self.assertEqual(info.page_url, "https://github.com/example/project/blob/v1.2.0/config/sub.txt")

    def test_encoded_slash_in_branch_name(self):
        info = resolve_github_url("https://raw.githubusercontent.com/example/project/refs/heads/feature%2Fstable/config/sub.txt")
        self.assertEqual(info.ref, "feature/stable")
        self.assertEqual(info.path, "config/sub.txt")
        self.assertIn("feature%2Fstable", info.raw_url)

    def test_github_raw_route(self):
        info = resolve_github_url("https://github.com/example/project/raw/main/sub.txt")
        self.assertEqual(info.raw_url, "https://raw.githubusercontent.com/example/project/main/sub.txt")

    def test_gist_page_resolves_single_file(self):
        sample = {"files": {"sub.txt": {"raw_url": "https://gist.githubusercontent.com/example/123/raw/rev/sub.txt"}}}
        with patch("monitor_core._read_json", return_value=sample):
            info = resolve_github_url("https://gist.github.com/example/123")
        self.assertEqual(info.kind, "gist")
        self.assertEqual(info.gist_filename, "sub.txt")
        self.assertEqual(info.raw_url, sample["files"]["sub.txt"]["raw_url"])

    def test_gist_page_rejects_ambiguous_multiple_files(self):
        sample = {"files": {"a.txt": {"raw_url": "https://example/a"}, "b.txt": {"raw_url": "https://example/b"}}}
        with patch("monitor_core._read_json", return_value=sample):
            with self.assertRaises(LinkError):
                resolve_github_url("https://gist.github.com/example/123")

    def test_gist_raw_url(self):
        info = resolve_github_url("https://gist.githubusercontent.com/example/123/raw/rev/sub.txt")
        self.assertEqual(info.kind, "gist")
        self.assertEqual(info.raw_url, "https://gist.githubusercontent.com/example/123/raw/rev/sub.txt")

    def test_raw_link_file_serialization_preserves_order_and_deduplicates(self):
        links = ["https://raw.githubusercontent.com/a/b/main/2.txt", "", "https://raw.githubusercontent.com/a/b/main/1.txt", "https://raw.githubusercontent.com/a/b/main/2.txt"]
        self.assertEqual(serialize_raw_link_list(links),
                         "https://raw.githubusercontent.com/a/b/main/2.txt\nhttps://raw.githubusercontent.com/a/b/main/1.txt\n")
        self.assertEqual(serialize_raw_link_list([]), "")

    def test_extract_urls_from_clipboard_text(self):
        text = ("Here are links: https://github.com/example/repo/blob/main/sub.txt,\n"
                "https://raw.githubusercontent.com/example/repo/main/other.txt\n"
                "(https://gist.github.com/example/123)")
        self.assertEqual(extract_github_urls(text), [
            "https://github.com/example/repo/blob/main/sub.txt",
            "https://raw.githubusercontent.com/example/repo/main/other.txt",
            "https://gist.github.com/example/123",
        ])

    def test_rejects_non_github_urls(self):
        with self.assertRaises(LinkError):
            resolve_github_url("https://example.com/subscription.txt")

    def test_line_count(self):
        self.assertEqual(count_text_lines(b""), 0)
        self.assertEqual(count_text_lines(b"vmess://abc"), 1)
        self.assertEqual(count_text_lines(b"one\r\ntwo\r\n"), 2)
        self.assertEqual(count_text_lines("سلام\nدنیا\n".encode("utf-8")), 2)
        self.assertEqual(count_text_lines(b"one\n\n"), 2)

    def test_updated_compare(self):
        self.assertTrue(is_newer("2026-12-17T10:00:00Z", "2026-12-16T10:00:00Z"))
        self.assertFalse(is_newer("2026-12-16T10:00:00Z", "2026-12-17T10:00:00Z"))
        self.assertFalse(is_newer(None, "2026-12-16T10:00:00Z"))

    def test_local_timestamp_format(self):
        value = format_timestamp("2026-12-17T10:00:00Z", "en")
        self.assertIn("2026-12-17", value)
        self.assertIn(":", value)
        self.assertTrue(any(ch in format_timestamp("2026-12-17T10:00:00Z", "fa") for ch in "۰۱۲۳۴۵۶۷۸۹"))

    def test_base64_subscription_format(self):
        decoded = "vmess://first-node\nvless://second-node\n"
        payload = base64.b64encode(decoded.encode("utf-8"))
        self.assertEqual(detect_subscription_format(payload), "base64")
        self.assertEqual(count_text_lines(payload), 1)

    def test_normal_subscription_format(self):
        self.assertEqual(detect_subscription_format(b"vmess://short-link"), "normal")
        self.assertEqual(detect_subscription_format(b"vless://example.test:443?type=ws"), "normal")

    def test_protocol_prefixes_are_normal_even_when_single_line(self):
        samples = (
            b"ss://short-link",
            b"vless://node.example:443?type=ws",
            b"vmess://short-link",
            b"hysteria2://node.example:443",
            b"trojan://password@node.example:443",
            b"tuic://uuid:password@node.example:443",
        )
        for payload in samples:
            with self.subTest(payload=payload):
                self.assertEqual(detect_subscription_format(payload), "normal")

    def test_base64_encoded_single_line_decodes_to_protocol_list(self):
        decoded = "vless://node-one\nss://node-two\nhysteria2://node-three\n"
        payload = base64.b64encode(decoded.encode("utf-8"))
        self.assertEqual(count_text_lines(payload), 1)
        self.assertEqual(detect_subscription_format(payload), "base64")

    def test_file_size_is_exact_content_size_and_cached_on_304(self):
        info = resolve_github_url("https://github.com/example/project/blob/main/sub.txt")
        body = b"vless://node-one\n"
        modified = "Fri, 18 Dec 2026 10:30:00 GMT"
        with patch("monitor_core._request_bytes", return_value=(body, {"etag": '"bytes"', "last-modified": modified})), \
             patch("monitor_core._github_file_updated_at", return_value=("2026-12-18T10:30:00Z", None)):
            result = inspect_link(info)
        self.assertEqual(result["file_size_bytes"], len(body))
        with patch("monitor_core._request_raw_with_etag", return_value=(None, {}, True)), \
             patch("monitor_core._github_file_updated_at") as metadata:
            cached = inspect_link(
                info, previous_etag='"bytes"', cached_line_count=1, cached_format="normal",
                cached_file_size_bytes=len(body), cached_updated_at="2026-12-18T10:30:00Z",
                cached_metadata_source="commit",
            )
        self.assertEqual(cached["file_size_bytes"], len(body))
        self.assertTrue(cached["unchanged"])
        metadata.assert_not_called()

    def test_jalali_date_conversion(self):
        self.assertEqual(gregorian_to_jalali(2026, 3, 21), (1405, 1, 1))
        self.assertEqual(gregorian_to_jalali(2026, 12, 18), (1405, 9, 27))
        self.assertEqual(gregorian_to_jalali(2025, 3, 20), (1403, 12, 30))
        self.assertEqual(jalali_to_gregorian(1405, 1, 1), dt.date(2026, 3, 21))
        self.assertEqual(jalali_to_gregorian(1405, 9, 27), dt.date(2026, 12, 18))
        self.assertIn("۱۴۰۵/۰۹/۲۷", format_timestamp("2026-12-18T12:00:00Z", "fa"))

    def test_relative_age_localization(self):
        now = dt.datetime(2026, 12, 18, 12, 0, tzinfo=dt.datetime.now().astimezone().tzinfo)
        stamp = (now - dt.timedelta(hours=2, minutes=5)).isoformat()
        self.assertEqual(format_relative_age(stamp, "en", now=now), "2 hours 5 min ago")
        self.assertIn("۲ ساعت", format_relative_age(stamp, "fa", now=now))
        seconds_stamp = (now - dt.timedelta(seconds=10)).isoformat()
        self.assertEqual(format_relative_age(seconds_stamp, "en", now=now), "10 seconds ago")
        self.assertEqual(format_relative_age(seconds_stamp, "fa", now=now), "۱۰ ثانیه پیش")
        day_stamp = (now - dt.timedelta(hours=24, minutes=10)).isoformat()
        self.assertEqual(format_relative_age(day_stamp, "en", now=now), "1 day 10 min ago")
        self.assertEqual(format_relative_age(day_stamp, "fa", now=now), "۱ روز و ۱۰ دقیقه پیش")
        self.assertTrue(format_relative_age(None, "fa").startswith("نامشخص"))

    def test_raw_last_modified_fallback_populates_date_when_api_is_unavailable(self):
        info = resolve_github_url("https://github.com/example/project/blob/main/sub.txt")
        modified = "Thu, 18 Dec 2026 10:30:00 GMT"
        with patch("monitor_core._request_bytes", return_value=(b"vless://node\n", {"etag": '"abc"', "last-modified": modified})), \
             patch("monitor_core._github_file_updated_at", return_value=(None, "API rate limit exceeded")):
            result = inspect_link(info)
        self.assertEqual(result["line_count"], 1)
        self.assertEqual(result["format"], "normal")
        self.assertEqual(result["updated_at"], modified)
        self.assertEqual(result["metadata_source"], "last-modified")
        self.assertIsNone(result["metadata_error"])

    def test_unchanged_etag_reuses_cached_inspection_without_api_request(self):
        info = resolve_github_url("https://github.com/example/project/blob/main/sub.txt")
        cached_updated = "2026-12-17T10:00:00Z"
        with patch("monitor_core._request_raw_with_etag", return_value=(None, {}, True)), \
             patch("monitor_core._github_file_updated_at") as metadata:
            result = inspect_link(
                info, previous_etag='"same"', previous_last_modified="Thu, 17 Dec 2026 10:00:00 GMT",
                cached_line_count=2, cached_format="base64", cached_file_size_bytes=128,
                cached_updated_at=cached_updated, cached_metadata_source="commit",
            )
        self.assertTrue(result["unchanged"])
        self.assertEqual(result["updated_at"], cached_updated)
        self.assertEqual(result["line_count"], 2)
        self.assertEqual(result["format"], "base64")
        metadata.assert_not_called()

    def test_unchanged_etag_repairs_missing_cached_timestamp(self):
        info = resolve_github_url("https://github.com/example/project/blob/main/sub.txt")
        timestamp = "2026-12-18T14:25:11Z"
        modified = "Fri, 18 Dec 2026 14:25:11 GMT"
        with patch("monitor_core._request_raw_with_etag", return_value=(None, {"last-modified": modified}, True)), \
             patch("monitor_core._github_file_updated_at", return_value=(timestamp, None)) as metadata:
            result = inspect_link(
                info, previous_etag='"same"', previous_last_modified=modified,
                cached_line_count=14, cached_format="normal", cached_file_size_bytes=140,
                cached_updated_at=None, cached_metadata_source=None,
            )
        self.assertTrue(result["unchanged"] is False)
        self.assertEqual(result["updated_at"], timestamp)
        self.assertEqual(result["line_count"], 14)
        self.assertEqual(result["file_size_bytes"], 140)
        self.assertEqual(result["format"], "normal")
        self.assertEqual(result["metadata_source"], "commit")
        metadata.assert_called_once()


class CDNAndRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.info = resolve_github_url(
            "https://github.com/example/project/blob/main/config/subscription.txt"
        )

    def test_repository_has_multiple_free_cdn_fallback_endpoints(self):
        sources = alternate_raw_sources(self.info)
        urls = [url for _name, url in sources]
        self.assertEqual(sources, [
            ("jsDelivr", "https://cdn.jsdelivr.net/gh/example/project@main/config/subscription.txt"),
            ("GitHack", "https://raw.githack.com/example/project/main/config/subscription.txt"),
            ("Statically", "https://cdn.statically.io/gh/example/project@main/config/subscription.txt"),
        ])

    def test_gist_statically_url_uses_documented_path_shape(self):
        gist = resolve_github_url(
            "https://gist.githubusercontent.com/example/123/raw/abcdef/sub.txt"
        )
        statically = [url for name, url in alternate_raw_sources(gist) if name == "Statically Gist"]
        self.assertEqual(
            statically,
            ["https://cdn.statically.io/gist/example/123/raw/abcdef/sub.txt"],
        )
        gist_names = [name for name, _url in alternate_raw_sources(gist)]
        self.assertEqual(gist_names, ["GitHack Gist", "Statically Gist", "GitHack Gist CDN"])

    def test_raw_rate_limit_falls_back_to_first_available_cdn(self):
        payload = b"vless://node.example:443\n"
        origin_error = HTTPError(self.info.raw_url, 429, "Too Many Requests", {}, None)
        called = []

        def fake_raw(url, **kwargs):
            called.append(url)
            if url == self.info.raw_url:
                raise origin_error
            if "cdn.jsdelivr.net" in url:
                return payload, {"etag": '"cdn-copy"'}, False
            raise AssertionError(f"Unexpected fallback URL: {url}")

        with patch("monitor_core._request_raw_with_etag", side_effect=fake_raw), \
             patch("monitor_core._github_file_updated_at", return_value=("2026-12-20T08:00:00Z", None)):
            result = inspect_link(self.info)

        self.assertEqual(result["line_count"], 1)
        self.assertEqual(result["file_size_bytes"], len(payload))
        self.assertEqual(result["raw_source_name"], "jsDelivr")
        self.assertTrue(result["cdn_url"].startswith("https://cdn.jsdelivr.net/"))
        self.assertEqual(result["cdn_etag"], '"cdn-copy"')
        self.assertEqual(called[0], self.info.raw_url)
        self.assertEqual(len(called), 2)

    def test_fallback_moves_to_next_cdn_when_previous_provider_is_rate_limited(self):
        payload = b"vless://node.example:443\n"
        origin_error = HTTPError(self.info.raw_url, 403, "Forbidden", {}, None)
        called = []

        def fake_raw(url, **kwargs):
            called.append(url)
            if url == self.info.raw_url:
                raise origin_error
            if "cdn.jsdelivr.net" in url or "raw.githack.com" in url:
                raise HTTPError(url, 429, "Too Many Requests", {}, None)
            if "cdn.statically.io" in url:
                return payload, {"etag": '"statically-copy"'}, False
            raise AssertionError(f"Unexpected fallback URL: {url}")

        with patch("monitor_core._request_raw_with_etag", side_effect=fake_raw), \
             patch("monitor_core._github_file_updated_at", return_value=(None, "API rate limit exceeded")):
            result = inspect_link(self.info)

        self.assertEqual(result["raw_source_name"], "Statically")
        self.assertTrue(result["cdn_url"].startswith("https://cdn.statically.io/"))
        self.assertEqual(called[-1], result["cdn_url"])
        self.assertEqual(len(called), 4)

    def test_all_routes_failed(self):
        with patch("monitor_core._request_raw_with_etag", side_effect=HTTPError(self.info.raw_url,429,"Limit",{},None)) as fetch, patch("monitor_core._github_file_updated_at",return_value=(None,"API limit")):
            result = inspect_link(self.info)
        self.assertTrue(result["content_error"])
        self.assertEqual(fetch.call_count, 4)

    def test_html_is_not_a_raw_file(self):
        responses = [(b"<html>blocked", {}, False), (b"login", {"content-type":"text/html"}, False),
                     (b"ss://example", {}, False)]
        with patch("monitor_core._request_raw_with_etag", side_effect=responses), patch("monitor_core._github_file_updated_at",return_value=(None,"API limit")):
            result = inspect_link(self.info)
        self.assertEqual(result["raw_source_name"], "GitHack")
        self.assertEqual(result["line_count"], 1)

    def test_cache_metadata_exception_does_not_lose_raw(self):
        with patch("monitor_core._request_raw_with_etag",return_value=(b"ss://example",{},False)), patch("monitor_core._github_file_updated_at",side_effect=TimeoutError()):
            result = inspect_link(self.info, previous_etag="old")
        self.assertIsNone(result["content_error"])
        self.assertEqual(result["line_count"],1)
        self.assertIsNone(result["etag"])

    def test_disabling_alternate_cdns_does_not_try_mirrors(self):
        origin_error = HTTPError(self.info.raw_url, 429, "Too Many Requests", {}, None)
        with patch("monitor_core._request_raw_with_etag", side_effect=origin_error) as request, \
             patch("monitor_core._github_file_updated_at", return_value=(None, "API rate limit exceeded")):
            result = inspect_link(self.info, use_alternate_cdns=False)
        request.assert_called_once()
        self.assertIsNone(result["line_count"])
        self.assertIn("HTTP 429", result["content_error"])

    def test_api_requests_are_serialized_across_workers(self):
        active = 0
        maximum_active = 0
        active_lock = threading.Lock()

        def fake_request(*_args, **_kwargs):
            nonlocal active, maximum_active
            with active_lock:
                active += 1
                maximum_active = max(maximum_active, active)
            time.sleep(0.01)
            with active_lock:
                active -= 1
            return b"{}", {"x-ratelimit-remaining": "10"}

        with patch("monitor_core._request_bytes", side_effect=fake_request), \
             patch.object(monitor_core, "_GITHUB_API_NEXT_REQUEST_AT", 0.0), \
             patch.object(monitor_core, "_GITHUB_API_COOLDOWN_UNTIL", 0.0), \
             patch.object(monitor_core, "_GITHUB_API_MIN_GAP_SECONDS", 0.0):
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(
                    lambda index: monitor_core._request_github_api_bytes(
                        f"https://api.github.com/repos/example/project/commits?path={index}",
                        timeout=5, max_bytes=1024,
                    ),
                    range(8),
                ))
        self.assertEqual(len(results), 8)
        self.assertEqual(maximum_active, 1)

    def test_api_pauses_when_success_response_reports_zero_remaining(self):
        reset_at = str(time.time() + 120)
        response_headers = {
            "x-ratelimit-remaining": "0",
            "x-ratelimit-reset": reset_at,
        }
        with patch("monitor_core._request_bytes", return_value=(b"{}", response_headers)) as request, \
             patch.object(monitor_core, "_GITHUB_API_NEXT_REQUEST_AT", 0.0), \
             patch.object(monitor_core, "_GITHUB_API_COOLDOWN_UNTIL", 0.0), \
             patch.object(monitor_core, "_GITHUB_API_MIN_GAP_SECONDS", 0.0):
            monitor_core._request_github_api_bytes(
                "https://api.github.com/rate_limit", timeout=5, max_bytes=1024
            )
            with self.assertRaises(GitHubAPIRateLimitCooldownError):
                monitor_core._request_github_api_bytes(
                    "https://api.github.com/repos/example/project", timeout=5, max_bytes=1024
                )
        request.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)

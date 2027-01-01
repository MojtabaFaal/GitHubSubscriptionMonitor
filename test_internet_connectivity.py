"""Regression tests for the TimeServerTester-compatible Internet diagnostics."""
from __future__ import annotations

import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import internet_connectivity as net


class FakeResponse:
    def __init__(self, status=200, body=b"", url="https://example.test/", headers=None):
        self.status = status
        self._body = body
        self._url = url
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def geturl(self):
        return self._url

    def read(self, size=-1):
        return self._body[:size] if size >= 0 else self._body


class InternetConnectivityTests(unittest.TestCase):
    def test_reference_config_has_all_36_time_server_tester_endpoints(self):
        config = net.load_config()
        self.assertEqual(len(config["endpoints"]), 36)
        self.assertEqual([x["id"] for x in config["endpoints"]], list(range(1, 32)) + list(range(41, 46)))
        self.assertEqual(config["defaults"]["max_workers"], 20)
        self.assertEqual(config["defaults"]["timeout_seconds"], 5)

    def test_status_check_passes_expected_http_code(self):
        endpoint = {"id": 1, "url": "https://example.test/", "check_type": "status", "expected_status": [200]}
        with patch.object(net, "urlopen", return_value=FakeResponse(200, b"ok")):
            result = net.check_endpoint(endpoint)
        self.assertTrue(result["http_reached"])
        self.assertTrue(result["check_passed"])
        self.assertEqual(result["http_status"], 200)

    def test_http_403_means_server_reached_but_validation_failed(self):
        endpoint = {"id": 1, "url": "https://example.test/", "check_type": "status", "expected_status": [200]}
        error = HTTPError(endpoint["url"], 403, "Forbidden", {}, io.BytesIO(b"blocked"))
        with patch.object(net, "urlopen", side_effect=error):
            result = net.check_endpoint(endpoint)
        self.assertTrue(result["http_reached"])
        self.assertFalse(result["check_passed"])
        self.assertEqual(result["http_status"], 403)

    def test_validation_text_empty_and_json_field(self):
        self.assertTrue(net._validate_response(
            {"check_type": "text_contains", "expected_status": [200], "expected_text": "SUCCESS"},
            200, b"success!",
        )[0])
        self.assertTrue(net._validate_response(
            {"check_type": "empty_body", "expected_status": [204]}, 204, b" \n",
        )[0])
        self.assertTrue(net._validate_response(
            {"check_type": "json_field", "expected_status": [200], "expected_json_field": "info.name", "expected_json_value": "pip"},
            200, json.dumps({"info": {"name": "pip"}}).encode(),
        )[0])

    def test_independent_provider_quorum_does_not_double_count_one_provider(self):
        same_provider = [
            {"id": 1, "provider": "Google", "independence_group": "google", "http_reached": True, "check_passed": True},
            {"id": 4, "provider": "Google", "independence_group": "google", "http_reached": True, "check_passed": True},
        ]
        summary = net.summarize(same_provider, required_providers=2)
        self.assertEqual(summary["independent_provider_groups_reached"], 1)
        self.assertFalse(summary["http_network_reachable"])
        same_provider.append({"id": 5, "provider": "Microsoft", "independence_group": "microsoft", "http_reached": True, "check_passed": False})
        summary = net.summarize(same_provider, required_providers=2)
        self.assertTrue(summary["http_network_reachable"])
        self.assertFalse(summary["internet_confirmed_by_expected_checks"])

    def test_unreachable_ipv6_result_can_be_ignored_by_caller(self):
        endpoint = next(x for x in net.load_config()["endpoints"] if x["id"] == 3)
        with patch.object(net, "urlopen", side_effect=URLError("network unreachable")):
            result = net.check_endpoint(endpoint)
        self.assertFalse(result["http_reached"])
        self.assertTrue(result["ipv6_only"])


if __name__ == "__main__":
    unittest.main()

"""HTTP connectivity checks using the same validation model as TimeServerTester.

This module intentionally uses only Python's standard library.
"""
from __future__ import annotations

import ipaddress
import json
import socket
import ssl
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

CONFIG_PATH = Path(__file__).with_name("internet_check_urls.json")


def load_config(path: str | None = None) -> dict[str, Any]:
    config_path = Path(path) if path else CONFIG_PATH
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Internet-check configuration not found: {config_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {config_path}: {exc}") from exc
    if not isinstance(config.get("endpoints"), list):
        raise ValueError("The Internet-check JSON must contain an 'endpoints' list")
    return config


def _read_json_field(data: Any, dotted_path: str) -> Any:
    value = data
    for part in dotted_path.split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise KeyError(dotted_path)
    return value


def _validate_response(endpoint: dict[str, Any], status: int, body: bytes) -> tuple[bool, str]:
    expected_status = endpoint.get("expected_status") or []
    if expected_status and status not in expected_status:
        return False, f"Unexpected HTTP status: {status}"
    check_type = endpoint.get("check_type", "status")
    text = body.decode("utf-8", errors="replace")
    if check_type == "status":
        return True, "HTTP status is expected"
    if check_type == "empty_body":
        return (True, "Expected empty response body received") if not body.strip() else (False, "Expected an empty response body")
    if check_type == "text_contains":
        expected = str(endpoint.get("expected_text") or "")
        return (True, "Expected text found") if expected.casefold() in text.casefold() else (False, f"Expected text not found: {expected!r}")
    if check_type == "non_empty":
        return (True, "Non-empty response received") if body.strip() else (False, "Response body is empty")
    if check_type == "ip_address":
        try:
            parsed = ipaddress.ip_address(text.strip())
            return (True, "Valid public IP address received") if parsed.is_global else (False, "IP address is not globally routable")
        except ValueError:
            return False, "Response is not a valid IP address"
    if check_type == "json_field":
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return False, "Response is not valid JSON"
        field = endpoint.get("expected_json_field")
        if not field:
            return False, "JSON field was not configured"
        try:
            actual = _read_json_field(parsed, str(field))
        except KeyError:
            return False, f"JSON field not found: {field}"
        expected = endpoint.get("expected_json_value")
        return (True, f"JSON field {field} has the expected value") if actual == expected else (False, f"Unexpected JSON value for {field}: {actual!r}")
    return False, f"Unknown check_type: {check_type}"


def check_endpoint(endpoint: dict[str, Any], timeout: float = 5.0,
                   max_response_bytes: int = 65536, user_agent: str = "GitHubSubscriptionMonitor/1.0") -> dict[str, Any]:
    """Check one URL while distinguishing HTTP reachability from validation success."""
    url = str(endpoint["url"])
    headers = {"User-Agent": user_agent, "Accept": "*/*"}
    headers.update(endpoint.get("headers") or {})
    request = Request(url, headers=headers, method="GET")
    started = time.perf_counter()
    status: int | None = None
    body = b""
    final_url = url
    http_reached = False
    error = None
    try:
        with urlopen(request, timeout=float(timeout)) as response:
            http_reached = True
            status = int(response.status)
            final_url = response.geturl()
            body = response.read(int(max_response_bytes))
    except HTTPError as exc:
        # An HTTP 4xx/5xx response still proves that the remote server replied.
        http_reached = True
        status = int(exc.code)
        final_url = exc.geturl() or url
        try:
            body = exc.read(int(max_response_bytes))
        except OSError:
            body = b""
    except (URLError, TimeoutError, socket.timeout, ssl.SSLError, OSError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        error = str(reason)

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    if http_reached and status is not None:
        passed, message = _validate_response(endpoint, status, body)
    else:
        passed, message = False, error or "No HTTP response received"
    return {
        "id": endpoint.get("id"),
        "provider": endpoint.get("provider"),
        "name_en": endpoint.get("name_en"),
        "name_fa": endpoint.get("name_fa"),
        "url": url,
        "category": endpoint.get("category"),
        "independence_group": endpoint.get("independence_group"),
        "ipv6_only": bool(endpoint.get("ipv6_only", False)),
        "http_reached": http_reached,
        "check_passed": passed,
        "http_status": status,
        "elapsed_ms": elapsed_ms,
        "redirected": urlparse(final_url).netloc.casefold() != urlparse(url).netloc.casefold(),
        "final_url": final_url,
        "message": message,
        "error": error,
        "response_bytes_read": len(body),
    }


def summarize(results: list[dict[str, Any]], required_providers: int = 2) -> dict[str, Any]:
    """Count independent providers rather than counting duplicate URLs as providers."""
    reached_groups: set[str] = set()
    verified_groups: set[str] = set()
    for item in results:
        group = str(item.get("independence_group") or item.get("provider") or item.get("id"))
        if item.get("http_reached"):
            reached_groups.add(group)
        if item.get("check_passed"):
            verified_groups.add(group)
    return {
        "total_endpoints": len(results),
        "http_reached_count": sum(bool(item.get("http_reached")) for item in results),
        "check_passed_count": sum(bool(item.get("check_passed")) for item in results),
        "independent_provider_groups_reached": len(reached_groups),
        "independent_provider_groups_verified": len(verified_groups),
        "http_network_reachable": len(reached_groups) >= required_providers,
        "internet_confirmed_by_expected_checks": len(verified_groups) >= required_providers,
        "required_independent_providers": required_providers,
    }

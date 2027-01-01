# -*- coding: utf-8 -*-
"""GitHub URL normalization and subscription-file inspection."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import base64
import binascii
import json
import re
import socket
import ssl
import threading
import time

APP_USER_AGENT = "GitHubSubscriptionMonitor/1.0 (+https://github.com/MojtabaFaal)"
ALLOWED_PAGE_HOSTS = {"github.com", "www.github.com", "gist.github.com"}
ALLOWED_RAW_HOSTS = {"raw.githubusercontent.com", "gist.githubusercontent.com"}
DEFAULT_TIMEOUT = 20
DEFAULT_MAX_BYTES = 25 * 1024 * 1024

# GitHub recommends avoiding concurrent REST API requests. A shared lock keeps
# metadata lookups serialized across all file-inspection workers. The short gap
# between requests also avoids an unnecessary burst against the public API.
_GITHUB_API_LOCK = threading.Lock()
_GITHUB_API_NEXT_REQUEST_AT = 0.0
_GITHUB_API_COOLDOWN_UNTIL = 0.0
_GITHUB_API_COOLDOWN_REASON = ""
_GITHUB_API_MIN_GAP_SECONDS = 0.25


class GitHubAPIRateLimitCooldownError(RuntimeError):
    """Raised while a previously detected GitHub API rate limit is active."""


class RawSourceFallbackError(RuntimeError):
    """Raised when GitHub RAW and all configured alternate CDNs fail."""


class LinkError(ValueError):
    """An unsupported or malformed GitHub file URL."""


@dataclass(frozen=True)
class LinkInfo:
    original_input: str
    page_url: str
    raw_url: str
    kind: str  # repository or gist
    owner: str = ""
    repo: str = ""
    ref: str = ""
    path: str = ""
    gist_id: str = ""
    gist_filename: str = ""



def extract_github_urls(text: str) -> list[str]:
    """Extract HTTP(S) GitHub/Gist URLs from arbitrary clipboard or text content.

    URLs may be surrounded by punctuation or embedded in prose. Validation and
    canonicalization are deliberately delegated to resolve_github_url().
    """
    if not text:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for match in re.findall(r"https?://[^\s<>\"']+", str(text), flags=re.IGNORECASE):
        candidate = match.rstrip(".,;:!?)]}\u3002\uff0c\uff1b\uff1a")
        if candidate and candidate not in seen:
            found.append(candidate)
            seen.add(candidate)
    return found

def _clean_url(value: str) -> str:
    value = str(value or "").strip().strip("<>").strip()
    if not value:
        raise LinkError("خالی")
    if "\n" in value or "\r" in value or "\t" in value:
        raise LinkError("هر ورودی باید فقط یک لینک باشد")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https"):
        raise LinkError("فقط لینک‌های http یا https پذیرفته می‌شوند")
    if parts.username or parts.password or parts.port not in (None, 80, 443):
        raise LinkError("نشانی واردشده معتبر نیست")
    host = (parts.hostname or "").lower().rstrip(".")
    if host not in ALLOWED_PAGE_HOSTS | ALLOWED_RAW_HOSTS:
        raise LinkError("فقط لینک فایل‌های GitHub و GitHub Gist پذیرفته می‌شوند")
    if parts.scheme.lower() != "https":
        parts = parts._replace(scheme="https")
    # Strip tracking parameters but preserve GitHub's file selector when relevant.
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def _split_repo_path(parts) -> tuple[str, str, str, str]:
    segments = [unquote(x) for x in parts.path.split("/") if x]
    if len(segments) < 5:
        raise LinkError("لینک GitHub باید به یک فایل مشخص اشاره کند؛ لینک پوشه یا صفحهٔ مخزن کافی نیست")
    owner, repo = segments[0], segments[1]
    marker = segments[2]
    if marker not in {"blob", "raw"}:
        raise LinkError("لینک مخزن باید از نوع blob یا raw باشد")
    tail = segments[3:]
    # GitHub's newer raw links sometimes expose an explicit Git ref path:
    # /owner/repo/blob/refs/heads/main/file or /raw/refs/tags/v1/file.
    if len(tail) >= 4 and tail[0] == "refs" and tail[1] in {"heads", "tags"}:
        ref = tail[2]
        path = "/".join(tail[3:])
    else:
        ref = tail[0] if tail else ""
        path = "/".join(tail[1:])
    if not owner or not repo or not ref or not path:
        raise LinkError("مسیر فایل در لینک کامل نیست")
    return owner, repo.removesuffix(".git"), ref, path


def resolve_github_url(value: str, *, timeout: float = DEFAULT_TIMEOUT) -> LinkInfo:
    """Convert a GitHub file page/raw URL into its canonical browser and raw URLs.

    Supports github.com/owner/repo/blob/branch/path, GitHub's raw route,
    raw.githubusercontent.com links, and individual GitHub Gist files.
    """
    cleaned = _clean_url(value)
    parts = urlsplit(cleaned)
    host = (parts.hostname or "").lower()
    segments = [unquote(x) for x in parts.path.split("/") if x]

    if host in {"github.com", "www.github.com"}:
        owner, repo, ref, path = _split_repo_path(parts)
        page = urlunsplit(("https", "github.com", f"/{quote(owner)}/{quote(repo)}/blob/{quote(ref, safe='')}/{quote(path, safe='/')}", "", parts.fragment))
        raw = f"https://raw.githubusercontent.com/{quote(owner)}/{quote(repo)}/{quote(ref, safe='')}/{quote(path, safe='/')}"
        return LinkInfo(cleaned, page, raw, "repository", owner, repo, ref, path)

    if host == "raw.githubusercontent.com":
        if len(segments) < 4:
            raise LinkError("لینک RAW معتبر نیست؛ مسیر فایل ناقص است")
        owner, repo = segments[0], segments[1]
        if len(segments) >= 6 and segments[2] == "refs" and segments[3] in {"heads", "tags"}:
            ref = segments[4]
            path = "/".join(segments[5:])
        else:
            ref = segments[2]
            path = "/".join(segments[3:])
        if not owner or not repo or not ref or not path:
            raise LinkError("مسیر فایل در لینک RAW کامل نیست")
        page = f"https://github.com/{quote(owner)}/{quote(repo)}/blob/{quote(ref, safe='')}/{quote(path, safe='/')}"
        raw = f"https://raw.githubusercontent.com/{quote(owner)}/{quote(repo)}/{quote(ref, safe='')}/{quote(path, safe='/')}"
        return LinkInfo(cleaned, page, raw, "repository", owner, repo, ref, path)

    if host == "gist.githubusercontent.com":
        if len(segments) < 2:
            raise LinkError("لینک RAW مربوط به Gist معتبر نیست")
        owner, gist_id = segments[0], segments[1]
        # raw/[revision/]filename; identify the filename using the tail segment.
        filename = segments[-1] if len(segments) >= 3 else ""
        page = f"https://gist.github.com/{quote(owner)}/{quote(gist_id)}"
        raw = cleaned.split("?", 1)[0].split("#", 1)[0]
        return LinkInfo(cleaned, page, raw, "gist", owner=owner, gist_id=gist_id, gist_filename=filename)

    if host == "gist.github.com":
        if len(segments) < 2:
            raise LinkError("لینک Gist معتبر نیست")
        owner, gist_id = segments[0], segments[1]
        filename = ""
        # A regular Gist page can expose many files. Use the URL filename if
        # supplied; otherwise the API resolver below accepts only a single-file Gist.
        if len(segments) >= 4 and segments[2] in {"raw", ""}:
            filename = segments[-1]
        gist_json = _read_json(f"https://api.github.com/gists/{quote(gist_id)}", timeout=timeout)
        files = gist_json.get("files") or {}
        if not files:
            raise LinkError("این Gist فایل قابل‌خواندنی ندارد")
        if filename and filename not in files:
            matching = [name for name in files if name.endswith(filename)]
            if len(matching) == 1:
                filename = matching[0]
        if not filename:
            if len(files) != 1:
                raise LinkError("این Gist چند فایل دارد؛ لینک RAW فایل موردنظر را وارد کنید")
            filename = next(iter(files))
        file_info = files.get(filename)
        if not file_info or not file_info.get("raw_url"):
            raise LinkError("آدرس RAW فایل Gist از GitHub دریافت نشد")
        page = f"https://gist.github.com/{quote(owner)}/{quote(gist_id)}"
        return LinkInfo(cleaned, page, str(file_info["raw_url"]), "gist", owner=owner, gist_id=gist_id, gist_filename=filename)

    raise LinkError("نوع لینک پشتیبانی نمی‌شود")


_tls_lock = threading.Lock()
_tls_context = None


def _shared_tls():
    """Reuse the system trust store across workers without sharing sockets."""
    global _tls_context
    with _tls_lock:
        if _tls_context is None:
            context = ssl.create_default_context()
            context.set_alpn_protocols(["http/1.1"])
            _tls_context = context
        return _tls_context


def _request_bytes(url: str, *, timeout: float, max_bytes: int, accept: str = "*/*",
                   extra_headers: dict[str, str] | None = None,
                   cache_bypass: bool = True) -> tuple[bytes, dict[str, str]]:
    request_headers = {"User-Agent": APP_USER_AGENT, "Accept": accept}
    # Do not ask a CDN to bypass its cache: the whole point of the fallback is
    # to serve a cached copy when the GitHub origin is rate-limited.
    if cache_bypass:
        request_headers["Cache-Control"] = "no-cache"
    if extra_headers:
        request_headers.update(extra_headers)
    request = Request(url, headers=request_headers)
    with urlopen(request, timeout=timeout, context=_shared_tls()) as response:
        headers = {k.lower(): v for k, v in response.headers.items()}
        declared = headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > max_bytes:
            raise ValueError(f"حجم فایل از حد مجاز {max_bytes // (1024 * 1024)} مگابایت بیشتر است")
        buffer = bytearray()
        total = 0
        while True:
            chunk = response.read(64 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"حجم فایل از حد مجاز {max_bytes // (1024 * 1024)} مگابایت بیشتر است")
            buffer.extend(chunk)
        return bytes(buffer), headers


def _request_github_api_bytes(url: str, *, timeout: float, max_bytes: int,
                              accept: str = "application/vnd.github+json") -> tuple[bytes, dict[str, str]]:
    """Perform one serialized GitHub REST API request and honor rate-limit headers."""
    global _GITHUB_API_NEXT_REQUEST_AT, _GITHUB_API_COOLDOWN_UNTIL, _GITHUB_API_COOLDOWN_REASON
    with _GITHUB_API_LOCK:
        now = time.monotonic()
        if _GITHUB_API_COOLDOWN_UNTIL > now:
            remaining = max(1, int(_GITHUB_API_COOLDOWN_UNTIL - now))
            reason = _GITHUB_API_COOLDOWN_REASON or "GitHub REST API rate limit"
            raise GitHubAPIRateLimitCooldownError(
                f"{reason}; retry in about {remaining} seconds."
            )
        wait_for = _GITHUB_API_NEXT_REQUEST_AT - now
        if wait_for > 0:
            time.sleep(wait_for)
        try:
            data, response_headers = _request_bytes(
                url, timeout=timeout, max_bytes=max_bytes, accept=accept
            )
            # The response may have consumed the final request in the primary
            # hourly quota. Pause before the next worker attempts another call.
            if str(response_headers.get("x-ratelimit-remaining", "")).strip() == "0":
                reset_header = response_headers.get("x-ratelimit-reset", "")
                try:
                    cooldown_seconds = max(1.0, float(reset_header) - time.time())
                except (TypeError, ValueError):
                    cooldown_seconds = 60.0
                cooldown_seconds = min(cooldown_seconds, 24 * 60 * 60)
                _GITHUB_API_COOLDOWN_UNTIL = time.monotonic() + cooldown_seconds
                _GITHUB_API_COOLDOWN_REASON = (
                    f"GitHub REST API rate limit: quota exhausted"
                )
            return data, response_headers
        except HTTPError as exc:
            response_headers = {str(k).lower(): str(v) for k, v in (exc.headers.items() if exc.headers else [])}
            remaining_header = response_headers.get("x-ratelimit-remaining", "")
            retry_after = response_headers.get("retry-after", "")
            reset_header = response_headers.get("x-ratelimit-reset", "")
            body = ""
            try:
                body = exc.read(4096).decode("utf-8", errors="replace").lower()
            except Exception:
                pass
            rate_limited = (
                exc.code == 429
                or remaining_header == "0"
                or bool(retry_after)
                or "rate limit" in body
                or "secondary rate limit" in body
            )
            if rate_limited:
                cooldown_seconds = 60.0
                try:
                    if retry_after:
                        cooldown_seconds = max(1.0, float(retry_after))
                    elif remaining_header == "0" and reset_header:
                        cooldown_seconds = max(1.0, float(reset_header) - time.time())
                except (TypeError, ValueError):
                    cooldown_seconds = 60.0
                cooldown_seconds = min(cooldown_seconds, 24 * 60 * 60)
                _GITHUB_API_COOLDOWN_UNTIL = time.monotonic() + cooldown_seconds
                _GITHUB_API_COOLDOWN_REASON = f"GitHub API rate limit"
            raise
        finally:
            _GITHUB_API_NEXT_REQUEST_AT = time.monotonic() + _GITHUB_API_MIN_GAP_SECONDS


def _read_json(url: str, *, timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    if (urlsplit(url).hostname or "").lower() == "api.github.com":
        data, _headers = _request_github_api_bytes(
            url, timeout=timeout, max_bytes=8 * 1024 * 1024,
            accept="application/vnd.github+json",
        )
    else:
        data, _headers = _request_bytes(
            url, timeout=timeout, max_bytes=8 * 1024 * 1024,
            accept="application/vnd.github+json",
        )
    obj = json.loads(data.decode("utf-8-sig"))
    if not isinstance(obj, dict):
        raise ValueError("پاسخ JSON گیت‌هاب معتبر نیست")
    return obj


def _github_file_updated_at_rest(info: LinkInfo, *, timeout: float) -> tuple[str | None, str | None]:
    """Return the latest commit timestamp for this exact file, not the repository."""
    if info.kind == "gist":
        try:
            obj = _read_json(f"https://api.github.com/gists/{quote(info.gist_id)}", timeout=timeout)
            return obj.get("updated_at"), None
        except Exception as exc:
            return None, str(exc)
    query = urlencode({"path": info.path, "per_page": 1, "sha": info.ref})
    endpoint = f"https://api.github.com/repos/{quote(info.owner)}/{quote(info.repo)}/commits?{query}"
    try:
        data, _headers = _request_github_api_bytes(
            endpoint, timeout=timeout, max_bytes=2 * 1024 * 1024,
            accept="application/vnd.github+json",
        )
        commits = json.loads(data.decode("utf-8-sig"))
        if not isinstance(commits, list) or not commits:
            return None, "No commit was found for this file on the selected branch or tag"
        commit = commits[0].get("commit") or {}
        stamp = (commit.get("committer") or {}).get("date") or (commit.get("author") or {}).get("date")
        if not stamp:
            return None, "GitHub returned a commit without a timestamp"
        return stamp, None
    except Exception as exc:
        return None, str(exc)


def _github_file_updated_at(info: LinkInfo, *, timeout: float) -> tuple[str | None, str | None]:
    """Use REST first, then the public exact-file history page (not repo history)."""
    stamp, error = _github_file_updated_at_rest(info, timeout=timeout)
    if stamp and parse_timestamp(stamp):
        return stamp, None
    if info.kind != "repository":
        return None, error or "No valid timestamp"
    base = f"https://github.com/{quote(info.owner, safe='')}/{quote(info.repo, safe='')}"
    suffix = f"/{quote(info.ref, safe='')}/{quote(info.path, safe='/')}"
    endpoint = base + "/commits" + suffix
    # GitHub's file-page latest-commit endpoint is path-specific. It is not
    # a REST API endpoint and may change or be unavailable without notice.
    try:
        latest_url = base + "/latest-commit" + suffix
        data, _ = _request_bytes(latest_url, timeout=timeout, max_bytes=512 * 1024,
                                 accept="application/json")
        obj = json.loads(data.decode("utf-8-sig"))
        oid = obj.get("oid", "")
        stamp = obj.get("date") or obj.get("committedDate")
        if isinstance(oid, str) and re.fullmatch(r"[0-9a-fA-F]{40}", oid) and isinstance(stamp, str) and parse_timestamp(stamp):
            return stamp, None
    except Exception:
        pass
    try:
        data, _ = _request_bytes(endpoint, timeout=timeout, max_bytes=8 * 1024 * 1024,
                                 accept="application/json, text/html")
        from html.parser import HTMLParser
        class EmbeddedJSON(HTMLParser):
            def __init__(self):
                super().__init__(); self.active = False; self.parts = []; self.documents = []
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "script" and attrs.get("type") == "application/json" and attrs.get("data-target") == "react-app.embeddedData":
                    self.active = True; self.parts = []
            def handle_data(self, data):
                if self.active: self.parts.append(data)
            def handle_endtag(self, tag):
                if tag == "script" and self.active:
                    self.active = False
                    try: self.documents.append(json.loads("".join(self.parts)))
                    except ValueError: pass
        text = data.decode("utf-8-sig")
        try: documents = [json.loads(text)]
        except ValueError:
            parser = EmbeddedJSON(); parser.feed(text); documents = parser.documents
        for doc in documents:
            if not isinstance(doc, dict): continue
            payload = doc.get("payload", doc)
            if not isinstance(payload, dict): continue
            # Require the response to identify the exact requested file. Never
            # accept a repository-wide history page or a generic HTML date.
            path = payload.get("path") or payload.get("filePath")
            if path != info.path: continue
            groups = payload.get("commitGroups") or []
            if not isinstance(groups, list) or not groups: continue
            commits = groups[0].get("commits", [])
            if not commits: continue
            commit = commits[0]
            stamp = commit.get("committedDate") or commit.get("committerDate") or commit.get("authoredDate")
            if isinstance(stamp, str) and parse_timestamp(stamp):
                return stamp, None
        return None, (error or "REST timestamp unavailable") + "; exact-file web history unavailable"
    except Exception as exc:
        return None, (error or "REST timestamp unavailable") + "; web history: " + str(exc)


def _request_raw_with_etag(url: str, *, timeout: float, max_bytes: int, etag: str | None,
                           last_modified: str | None = None,
                           cache_bypass: bool = True):
    """Fetch one RAW URL conditionally; validators must belong to this URL."""
    extra: dict[str, str] = {}
    if etag:
        extra["If-None-Match"] = etag
    if last_modified:
        extra["If-Modified-Since"] = last_modified
    try:
        payload, headers = _request_bytes(
            url, timeout=timeout, max_bytes=max_bytes,
            extra_headers=extra or None, cache_bypass=cache_bypass,
        )
        return payload, headers, False
    except HTTPError as exc:
        if exc.code == 304 and (etag or last_modified):
            return None, {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}, True
        raise


def alternate_raw_sources(info: LinkInfo) -> list[tuple[str, str]]:
    """Build RAW file routes for repositories and Gists."""
    if info.kind == "gist":
        parts = urlsplit(info.raw_url)
        if (parts.hostname or "").lower() != "gist.githubusercontent.com":
            return []
        path = parts.path
        # Statically's documented Gist route is /gist/:user/:gist_id/raw/:commit/:file.
        # The raw.githubusercontent.com path already contains owner and gist id,
        # so remove those first two path components before composing the CDN URL.
        path_parts = [part for part in path.split("/") if part]
        gist_tail = "/".join(quote(unquote(part), safe="") for part in path_parts[2:])
        statically_path = f"/gist/{quote(info.owner, safe='')}/{quote(info.gist_id, safe='')}"
        if gist_tail:
            statically_path += f"/{gist_tail}"
        return [
            ("GitHack Gist", urlunsplit(("https", "gist.githack.com", path, "", ""))),
            ("Statically Gist", f"https://cdn.statically.io{statically_path}"),
            # Same GitHack operator, separate cache-backed hostname: last resort.
            ("GitHack Gist CDN", urlunsplit(("https", "gistcdn.githack.com", path, "", ""))),
        ]

    owner = quote(info.owner, safe="")
    repo = quote(info.repo, safe="")
    ref = quote(info.ref, safe="")
    path = quote(info.path, safe="/")
    jsdelivr_path = f"/gh/{owner}/{repo}@{ref}/{path}"
    githack_path = f"/{owner}/{repo}/{ref}/{path}"
    return [
        ("jsDelivr", f"https://cdn.jsdelivr.net{jsdelivr_path}"),
        ("GitHack", f"https://raw.githack.com{githack_path}"),
        ("Statically", f"https://cdn.statically.io{jsdelivr_path}"),
    ]


def _validate_raw(payload, headers, unchanged=False):
    if unchanged:
        return
    mime = headers.get("content-type", "").split(";")[0].strip().lower()
    prefix = (payload or b"")[:1024].removeprefix(b"\xef\xbb\xbf").strip().lower()
    if (mime in {"text/html", "application/xhtml+xml"} or
            re.search(br"<(?:!doctype\s+html|html|head|body)(?:\s|>)", prefix)):
        raise ValueError("Expected RAW content, received HTML")


def _request_raw_with_fallback(info: LinkInfo, *, timeout: float, max_bytes: int,
                               etag: str | None, last_modified: str | None,
                               previous_cdn_url: str | None = None,
                               previous_cdn_etag: str | None = None,
                               previous_cdn_last_modified: str | None = None,
                               use_alternate_cdns: bool = True, cancel_event=None):
    """Try GitHub RAW first; use alternate CDNs only after a transient/rate error."""
    origin_url = info.raw_url
    # Socket timeout is the allowed inactivity per operation, not a
    # deadline for all downloads combined. A slow origin must not starve mirrors.
    if cancel_event is not None and cancel_event.is_set():
        raise InterruptedError("Cancelled")
    try:
        payload, headers, unchanged = _request_raw_with_etag(
            origin_url, timeout=timeout, max_bytes=max_bytes,
            etag=etag, last_modified=last_modified, cache_bypass=True,
        )
        _validate_raw(payload, headers, unchanged)
        return payload, headers, unchanged, origin_url, "GitHub RAW"
    except HTTPError as origin_error:
        if origin_error.code not in {403, 429, 500, 502, 503, 504}:
            raise
        if not use_alternate_cdns:
            raise
        origin_error_text = f"GitHub RAW HTTP {origin_error.code}"
    except (URLError, socket.timeout, TimeoutError, OSError, ValueError) as origin_error:
        if not use_alternate_cdns:
            raise
        reason = str(origin_error) or type(origin_error).__name__
        origin_error_text = f"GitHub RAW network error: {reason}"

    candidates = alternate_raw_sources(info)
    if not candidates:
        raise RawSourceFallbackError(f"{origin_error_text}; no compatible alternate CDN is available for this link")
    if previous_cdn_url:
        candidates.sort(key=lambda item: item[1] != previous_cdn_url)

    failures: list[str] = []
    for provider, url in candidates:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("Cancelled")
        is_previous = bool(previous_cdn_url and url == previous_cdn_url)
        try:
            payload, headers, unchanged = _request_raw_with_etag(
                url, timeout=timeout, max_bytes=max_bytes,
                etag=previous_cdn_etag if is_previous else None,
                last_modified=previous_cdn_last_modified if is_previous else None,
                cache_bypass=False,
            )
            _validate_raw(payload, headers, unchanged)
            return payload, headers, unchanged, url, provider
        except HTTPError as exc:
            failures.append(f"{provider}: HTTP {exc.code}")
        except (URLError, socket.timeout, TimeoutError, OSError, ValueError) as exc:
            failures.append(f"{provider}: {str(exc) or type(exc).__name__}")

    details = "; ".join(failures) if failures else "no alternate CDN responded"
    raise RawSourceFallbackError(f"{origin_error_text}; all alternate CDN sources failed ({details})")


def inspect_link(info: LinkInfo, *, timeout: float = DEFAULT_TIMEOUT,
                 max_bytes: int = DEFAULT_MAX_BYTES, previous_etag: str | None = None,
                 previous_last_modified: str | None = None,
                 cached_line_count: int | None = None, cached_format: str | None = None,
                 cached_file_size_bytes: int | None = None,
                 cached_updated_at: str | None = None,
                 cached_metadata_source: str | None = None,
                 previous_cdn_url: str | None = None,
                 previous_cdn_etag: str | None = None,
                 previous_cdn_last_modified: str | None = None,
                 use_alternate_cdns: bool = True, defer_metadata: bool = False, cancel_event=None) -> dict[str, Any]:
    """Inspect one subscription file.

    With defer_metadata the caller owns the separate commit queue.
    Otherwise, on the first inspection, the RAW download and GitHub commit lookup run in
    parallel. Later checks send If-None-Match. If the RAW ETag is unchanged,
    cached line count, format and commit timestamp are reused and the API call
    is skipped. This makes periodic rechecks much lighter for stable files.
    """
    started = time.monotonic()
    content_error: str | None = None
    metadata_error: str | None = None
    line_count: int | None = None
    file_size_bytes: int | None = None
    content_format: str | None = None
    updated_at: str | None = None
    metadata_source: str | None = None
    headers: dict[str, str] = {}
    # A single set of content facts belongs to just one provider.
    if previous_cdn_url:
        previous_etag = previous_last_modified = None
    conditional_cache = bool(
        previous_etag or previous_last_modified
        or (use_alternate_cdns and (previous_cdn_etag or previous_cdn_last_modified))
    )
    raw_source_url = info.raw_url
    raw_source_name = "GitHub RAW"
    cdn_etag = previous_cdn_etag
    cdn_last_modified = previous_cdn_last_modified

    unchanged = False
    if conditional_cache or defer_metadata:
        try:
            payload, headers, unchanged, raw_source_url, raw_source_name = _request_raw_with_fallback(
                info, timeout=timeout, max_bytes=max_bytes,
                etag=previous_etag, last_modified=previous_last_modified,
                previous_cdn_url=previous_cdn_url,
                previous_cdn_etag=previous_cdn_etag,
                previous_cdn_last_modified=previous_cdn_last_modified,
                use_alternate_cdns=use_alternate_cdns, cancel_event=cancel_event,
            )
            # Reuse a fully populated cache only when it also contains a usable
            # update timestamp. Older state files may have ETag/line-count/format
            # but no timestamp; returning here would make the date remain blank
            # forever even though a metadata lookup could now repair it.
            if (unchanged and cached_line_count is not None and cached_format and cached_updated_at
                    and cached_file_size_bytes is not None):
                return {
                    "line_count": cached_line_count,
                    "file_size_bytes": cached_file_size_bytes,
                    "format": cached_format,
                    "updated_at": cached_updated_at,
                    "metadata_source": cached_metadata_source or "commit",
                    "content_error": None,
                    "metadata_error": None,
                    "etag": previous_etag,
                    "last_modified": previous_last_modified,
                    "cdn_url": raw_source_url if raw_source_url != info.raw_url else None,
                    "cdn_etag": previous_cdn_etag if raw_source_url != info.raw_url else None,
                    "cdn_last_modified": previous_cdn_last_modified if raw_source_url != info.raw_url else None,
                    "raw_source_name": raw_source_name,
                    "content_type": None,
                    "unchanged": True,
                    "elapsed_seconds": round(time.monotonic() - started, 2),
                }
            if unchanged and payload is None and (cached_line_count is None or not cached_format or cached_file_size_bytes is None):
                # Older saved-state files may have a validator but lack one or more content facts.
                # Fetch the body once to backfill missing fields such as the exact file size.
                payload, headers = _request_bytes(
                    raw_source_url, timeout=timeout, max_bytes=max_bytes,
                    cache_bypass=(raw_source_url == info.raw_url),
                )
                _validate_raw(payload, headers)
                unchanged = False
            elif unchanged and payload is None:
                # Keep cached content facts, but continue to fetch the missing
                # commit timestamp below. HTTP 304 is not a reason to skip metadata.
                line_count = cached_line_count
                file_size_bytes = cached_file_size_bytes
                content_format = cached_format
            if payload is not None:
                line_count = count_text_lines(payload)
                file_size_bytes = len(payload)
                content_format = detect_subscription_format(payload)
        except (HTTPError, URLError, socket.timeout, TimeoutError, ValueError, OSError, RawSourceFallbackError) as exc:
            content_error = _friendly_network_error(exc)
    else:
        # Cold checks: overlap the RAW download and GitHub API metadata lookup.
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="GitHubFileInspect") as pool:
            raw_future = pool.submit(
                _request_raw_with_fallback, info, timeout=timeout, max_bytes=max_bytes,
                etag=None, last_modified=None,
                previous_cdn_url=previous_cdn_url,
                previous_cdn_etag=previous_cdn_etag,
                previous_cdn_last_modified=previous_cdn_last_modified,
                use_alternate_cdns=use_alternate_cdns, cancel_event=cancel_event,
            )
            meta_future = pool.submit(_github_file_updated_at, info, timeout=timeout)
            try:
                payload, headers, _unchanged, raw_source_url, raw_source_name = raw_future.result()
                line_count = count_text_lines(payload)
                file_size_bytes = len(payload)
                content_format = detect_subscription_format(payload)
            except (HTTPError, URLError, socket.timeout, TimeoutError, ValueError, OSError, RawSourceFallbackError) as exc:
                content_error = _friendly_network_error(exc)
            try:
                updated_at, metadata_error = meta_future.result()
                if updated_at:
                    metadata_source = "commit"
            except Exception as exc:
                metadata_error = _friendly_network_error(exc)

    if conditional_cache and not content_error and not defer_metadata:
        try:
            updated_at, metadata_error = _github_file_updated_at(info, timeout=timeout)
        except Exception as exc:
            metadata_error = _friendly_network_error(exc)
        if updated_at:
            metadata_source = "commit"

    # Some GitHub RAW responses expose Last-Modified even when the API is
    # rate-limited. Use it as an explicitly labelled fallback, never as if it
    # were an exact Git commit timestamp.
    if raw_source_url == info.raw_url:
        cdn_etag = None
        cdn_last_modified = None
    else:
        if raw_source_url != previous_cdn_url or not unchanged:
            previous_cdn_etag = previous_cdn_last_modified = None
        cdn_etag = headers.get("etag") or previous_cdn_etag
        cdn_last_modified = headers.get("last-modified") or previous_cdn_last_modified

    # Only trust Last-Modified as a fallback when it came directly from GitHub.
    if not unchanged:
        previous_etag = previous_last_modified = None
    raw_last_modified = (headers.get("last-modified") or previous_last_modified) if raw_source_url == info.raw_url else None
    if not updated_at and raw_last_modified:
        updated_at = raw_last_modified
        metadata_source = "last-modified"
        metadata_error = None

    return {
        "line_count": line_count,
        "file_size_bytes": file_size_bytes,
        "format": content_format,
        "updated_at": updated_at,
        "metadata_source": metadata_source,
        "content_error": content_error,
        "metadata_error": _friendly_network_error(metadata_error) if metadata_error else None,
        "etag": (headers.get("etag") or previous_etag) if raw_source_url == info.raw_url else previous_etag,
        "last_modified": (headers.get("last-modified") or previous_last_modified) if raw_source_url == info.raw_url else previous_last_modified,
        "cdn_url": raw_source_url if raw_source_url != info.raw_url else None,
        "cdn_etag": cdn_etag,
        "cdn_last_modified": cdn_last_modified,
        "raw_source_name": raw_source_name,
        "content_type": headers.get("content-type"),
        "unchanged": False,
        "elapsed_seconds": round(time.monotonic() - started, 2),
    }


def serialize_raw_link_list(raw_urls) -> str:
    """Return a deduplicated UTF-8 text document containing RAW URLs only.

    Input order is preserved, making it suitable for persisting the table's
    current sorted order to the user's active text document.
    """
    lines: list[str] = []
    seen: set[str] = set()
    for value in raw_urls:
        url = str(value or "").strip()
        if url and url not in seen:
            lines.append(url)
            seen.add(url)
    return "\n".join(lines) + ("\n" if lines else "")


def count_text_lines(data: bytes) -> int:
    """Count logical text lines; a final newline does not create an extra line."""
    if not data:
        return 0
    text = data.decode("utf-8-sig", errors="replace")
    if not text:
        return 0
    separators = r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]"
    return sum(1 for _ in re.finditer(separators, text)) + int(text[-1] not in "\n\r\v\f\x1c\x1d\x1e\x85\u2028\u2029")


def detect_subscription_format(data: bytes) -> str:
    """Classify a subscription as normal URI text or Base64-encoded content.

    Protocol URI lines take precedence, regardless of line count. Otherwise,
    Base64 is reported only if decoding succeeds and the decoded text contains
    recognizable proxy protocol URIs. This avoids misclassifying a one-line
    ``vless://`` or ``ss://`` file as Base64 merely because it has one line.
    """
    if not data:
        return "normal"
    text = data.decode("utf-8-sig", errors="replace").strip()
    if not text or "\ufffd" in text:
        return "normal"

    schemes = (
        "vmess", "vless", "trojan", "ss", "ssr", "socks", "socks5", "http", "https",
        "hysteria", "hysteria2", "hy2", "tuic", "wireguard", "wg", "juicity",
        "naive", "mieru", "anytls", "ssh",
    )
    scheme_pattern = re.compile(r"^(?:" + "|".join(re.escape(item) for item in schemes) + r")://", re.IGNORECASE)
    uri_search = re.compile(r"(?:^|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029])[^\S\r\n]*(?:" + "|".join(re.escape(item) for item in schemes) + r")://", re.IGNORECASE)
    if uri_search.search(text):
        # A normal subscription contains URI entries as plain text. If at least
        # one row begins with a recognized protocol URI, never label it Base64.
        return "normal"

    compact = re.sub(r"\s+", "", text)
    if len(compact) < 16 or len(compact) % 4 not in (0, 2, 3):
        return "normal"
    if not re.fullmatch(r"[A-Za-z0-9_+/=-]+", compact):
        return "normal"
    padded = compact + ("=" * ((4 - len(compact) % 4) % 4))
    try:
        decoded = base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8-sig")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return "normal"
    recognizable = uri_search.search(decoded)
    printable = sum(ch.isprintable() or ch in "\r\n\t" for ch in decoded)
    if recognizable and printable / max(1, len(decoded)) >= 0.90:
        # A single-line encoded payload commonly expands into many URI lines.
        # Wrapped Base64 is also accepted because whitespace was removed above.
        return "base64"
    return "normal"


def _friendly_network_error(exc: Exception | str) -> str:
    text = str(exc)
    if isinstance(exc, GitHubAPIRateLimitCooldownError):
        return text
    if isinstance(exc, RawSourceFallbackError):
        return text
    if isinstance(exc, HTTPError):
        if exc.code == 404:
            return "File or repository not found (HTTP 404); verify repository, branch and file path"
        if exc.code == 403:
            return "GitHub denied the request (HTTP 403); API rate limit or repository permissions may apply"
        if exc.code == 429:
            return "Too many requests (HTTP 429); retry after the rate limit window"
        return f"خطای HTTP {exc.code}: {exc.reason}"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return str(exc) or "Request timed out"
    if isinstance(exc, URLError):
        reason = getattr(exc, "reason", text)
        return f"خطای ارتباط شبکه: {reason}"
    return text[:500]


def parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone()
    except (TypeError, ValueError):
        try:
            parsed = parsedate_to_datetime(value)
            return parsed.astimezone()
        except Exception:
            return None


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    """Convert a Gregorian date to the Solar Hijri (Jalali) calendar."""
    g_days_in_month = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy + 1 if gm > 2 else gy
    days = (355666 + 365 * gy + (gy2 + 3) // 4 - (gy2 + 99) // 100
            + (gy2 + 399) // 400 + gd + g_days_in_month[gm - 1])
    jy = -1595 + 33 * (days // 12053)
    days %= 12053
    jy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        jy += (days - 1) // 365
        days = (days - 1) % 365
    if days < 186:
        jm = 1 + days // 31
        jd = 1 + days % 31
    else:
        jm = 7 + (days - 186) // 30
        jd = 1 + (days - 186) % 30
    return int(jy), int(jm), int(jd)


def jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    """Convert a Jalali date to Gregorian using the same tested forward map.

    The calendar-year window is searched rather than relying on a second
    independent leap-year implementation, keeping both directions consistent.
    """
    jy, jm, jd = int(jy), int(jm), int(jd)
    if not 1 <= jm <= 12 or jd < 1:
        raise ValueError("Invalid Jalali date")
    max_day = 31 if jm <= 6 else 30
    if jd > max_day:
        raise ValueError("Invalid Jalali day")
    anchor = date(jy + 621, 3, 10)
    for offset in range(0, 380):
        candidate = anchor + timedelta(days=offset)
        if gregorian_to_jalali(candidate.year, candidate.month, candidate.day) == (jy, jm, jd):
            return candidate
    raise ValueError("Invalid or unsupported Jalali date")


def _fa_digits(value: str) -> str:
    return value.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def format_timestamp(value: str | None, language: str = "en") -> str:
    parsed = parse_timestamp(value)
    if parsed is None:
        return "نامشخص" if language == "fa" else "Unknown"
    if language == "fa":
        year, month, day = gregorian_to_jalali(parsed.year, parsed.month, parsed.day)
        formatted = f"{year:04d}/{month:02d}/{day:02d}  {parsed:%H:%M:%S}"
        return _fa_digits(formatted)
    return parsed.strftime("%Y-%m-%d  %H:%M:%S")


def format_relative_age(value: str | None, language: str = "en", *, now: datetime | None = None) -> str:
    """Return a localized elapsed duration with seconds/minutes retained.

    The duration is intentionally more precise around day boundaries: a file
    updated 24 hours and 10 minutes ago is shown as such, not rounded down to
    the vague label "1 day ago".
    """
    parsed = parse_timestamp(value)
    if parsed is None:
        return "نامشخص" if language == "fa" else "Unknown"
    current = (now or datetime.now().astimezone())
    if current.tzinfo is None:
        current = current.astimezone()
    seconds = max(0, int((current - parsed).total_seconds()))
    if seconds == 0:
        return "همین حالا" if language == "fa" else "just now"

    minutes, _seconds = divmod(seconds, 60)
    hours, rem_minutes = divmod(minutes, 60)
    days, rem_seconds = divmod(seconds, 86400)
    rem_hours, rem_seconds = divmod(rem_seconds, 3600)
    rem_minutes = rem_seconds // 60

    if language == "fa":
        def n(value: int) -> str:
            return _fa_digits(str(value))
        if seconds < 60:
            return f"{n(seconds)} ثانیه پیش"
        if minutes < 60:
            return f"{n(minutes)} دقیقه پیش"
        if hours < 24:
            base = f"{n(hours)} ساعت"
            return base + (f" و {n(rem_minutes)} دقیقه" if rem_minutes else "") + " پیش"
        if days < 30:
            parts = [f"{n(days)} روز"]
            if rem_hours:
                parts.append(f"{n(rem_hours)} ساعت")
            if rem_minutes:
                parts.append(f"{n(rem_minutes)} دقیقه")
            return " و ".join(parts) + " پیش"
        months, rem_days = divmod(days, 30)
        if months < 12:
            parts = [f"{n(months)} ماه"]
            if rem_days:
                parts.append(f"{n(rem_days)} روز")
            return " و ".join(parts) + " پیش"
        years, rem_months = divmod(months, 12)
        parts = [f"{n(years)} سال"]
        if rem_months:
            parts.append(f"{n(rem_months)} ماه")
        return " و ".join(parts) + " پیش"

    if seconds < 60:
        return f"{seconds} second{'s' if seconds != 1 else ''} ago"
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''}" + (f" {rem_minutes} min" if rem_minutes else "") + " ago"
    if days < 30:
        parts = [f"{days} day{'s' if days != 1 else ''}"]
        if rem_hours:
            parts.append(f"{rem_hours} hour{'s' if rem_hours != 1 else ''}")
        if rem_minutes:
            parts.append(f"{rem_minutes} min")
        return " ".join(parts) + " ago"
    months, rem_days = divmod(days, 30)
    if months < 12:
        return f"{months} month{'s' if months != 1 else ''}" + (f" {rem_days} day{'s' if rem_days != 1 else ''}" if rem_days else "") + " ago"
    years, rem_months = divmod(months, 12)
    return f"{years} year{'s' if years != 1 else ''}" + (f" {rem_months} month{'s' if rem_months != 1 else ''}" if rem_months else "") + " ago"


def is_newer(new_value: str | None, old_value: str | None) -> bool:
    new_dt, old_dt = parse_timestamp(new_value), parse_timestamp(old_value)
    return bool(new_dt and old_dt and new_dt > old_dt)


def test_github_connectivity(timeout: float = 6.0) -> tuple[bool, str]:
    """Check real HTTPS access to GitHub's public API."""
    try:
        _request_bytes("https://api.github.com/rate_limit", timeout=timeout, max_bytes=256 * 1024,
                       accept="application/vnd.github+json")
        return True, "Connected"
    except HTTPError as exc:
        # A rate-limit response is an HTTP response: the network is up even
        # though the API will not currently serve metadata requests.
        if exc.code in (403, 429):
            return True, "Connected; GitHub API rate limit reached"
        return False, _friendly_network_error(exc)
    except Exception as exc:
        return False, _friendly_network_error(exc)

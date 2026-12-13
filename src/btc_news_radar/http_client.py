"""Conservative HTTP fetching: timeouts, size cap, bounded retry/backoff, 429/Retry-After,
conditional requests. No circumvention of blocks, paywalls, CAPTCHAs or logins."""
from __future__ import annotations

import os
import random
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Callable

import requests

TRANSIENT_STATUS = {500, 502, 503, 504}
BLOCKED_STATUS = {401, 403, 451}


@dataclass
class FetchResult:
    outcome: str  # OK | NOT_MODIFIED | FAILED_NETWORK | FAILED_HTTP | SOURCE_BLOCKED
    http_status: int | None = None
    body: bytes = b""
    content_type: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    attempts: int = 1


def build_user_agent(base: str, needs_contact: bool = False) -> str:
    """Append an operator-supplied contact (env var) if one is configured. Never invented."""
    contact = os.environ.get("BTC_NEWS_RADAR_CONTACT", "").strip()
    if contact:
        return f"{base} contact: {contact}"
    return base


def parse_retry_after(value: str | None, now_fn: Callable[[], float] = time.time) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        dt = parsedate_to_datetime(value)
        return max(0.0, dt.timestamp() - now_fn())
    except (TypeError, ValueError):
        return None


class HttpClient:
    def __init__(self, http_settings: dict, session_factory: Callable[[], requests.Session] | None = None,
                 sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None):
        self.s = http_settings
        self.session_factory = session_factory or requests.Session
        self.sleep = sleep
        self.rng = rng or random.Random()

    def _backoff(self, attempt: int) -> float:
        base = float(self.s.get("backoff_base_seconds", 1.0))
        cap = float(self.s.get("backoff_max_seconds", 20.0))
        return min(cap, base * (2 ** (attempt - 1))) + self.rng.uniform(0, base * 0.5)

    def _read_body(self, resp) -> bytes | None:
        limit = int(self.s["max_response_bytes"])
        chunks, total = [], 0
        for chunk in resp.iter_content(chunk_size=65536):
            total += len(chunk)
            if total > limit:
                return None
            chunks.append(chunk)
        return b"".join(chunks)

    def fetch(self, url: str, validators: dict | None = None, user_agent: str | None = None) -> FetchResult:
        headers = {
            "User-Agent": user_agent or self.s["user_agent"],
            "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.1",
            "Accept-Encoding": "gzip, deflate",
        }
        validators = validators or {}
        if validators.get("etag"):
            headers["If-None-Match"] = validators["etag"]
        if validators.get("last_modified"):
            headers["If-Modified-Since"] = validators["last_modified"]
        timeout = (float(self.s["connect_timeout_seconds"]), float(self.s["read_timeout_seconds"]))
        max_attempts = int(self.s["max_attempts"])
        max_retry_after = float(self.s.get("max_retry_after_seconds", 60))

        session = self.session_factory()
        last: FetchResult | None = None
        try:
            for attempt in range(1, max_attempts + 1):
                try:
                    resp = session.get(url, headers=headers, timeout=timeout, stream=True, allow_redirects=True)
                except requests.exceptions.RequestException as exc:
                    last = FetchResult("FAILED_NETWORK", error_code=type(exc).__name__,
                                       error_message=_short(str(exc)), attempts=attempt)
                    if attempt < max_attempts:
                        self.sleep(self._backoff(attempt))
                        continue
                    return last
                try:
                    status = resp.status_code
                    if status == 304:
                        return FetchResult("NOT_MODIFIED", http_status=304, attempts=attempt,
                                           etag=validators.get("etag"), last_modified=validators.get("last_modified"))
                    if status == 429:
                        wait = parse_retry_after(resp.headers.get("Retry-After"))
                        last = FetchResult("FAILED_HTTP", http_status=429, error_code="HTTP_429",
                                           error_message="Rate limited (HTTP 429)", attempts=attempt)
                        if attempt < max_attempts and (wait is None or wait <= max_retry_after):
                            self.sleep(wait if wait is not None else self._backoff(attempt))
                            continue
                        if wait is not None and wait > max_retry_after:
                            last.error_message = f"Rate limited (HTTP 429); Retry-After {int(wait)}s too long, not waiting"
                        return last
                    if status in TRANSIENT_STATUS:
                        last = FetchResult("FAILED_HTTP", http_status=status, error_code=f"HTTP_{status}",
                                           error_message=f"Server error (HTTP {status})", attempts=attempt)
                        if attempt < max_attempts:
                            self.sleep(self._backoff(attempt))
                            continue
                        return last
                    if status in BLOCKED_STATUS:
                        return FetchResult("SOURCE_BLOCKED", http_status=status, error_code=f"HTTP_{status}",
                                           error_message=f"Access refused by source (HTTP {status}); not bypassed",
                                           attempts=attempt)
                    if status >= 400:  # other 4xx: permanent, no retry
                        return FetchResult("FAILED_HTTP", http_status=status, error_code=f"HTTP_{status}",
                                           error_message=f"HTTP {status}", attempts=attempt)
                    if status != 200:
                        return FetchResult("FAILED_HTTP", http_status=status, error_code=f"HTTP_{status}",
                                           error_message=f"Unexpected HTTP {status}", attempts=attempt)
                    try:
                        body = self._read_body(resp)
                    except requests.exceptions.RequestException as exc:
                        last = FetchResult("FAILED_NETWORK", http_status=status, error_code=type(exc).__name__,
                                           error_message=_short(str(exc)), attempts=attempt)
                        if attempt < max_attempts:
                            self.sleep(self._backoff(attempt))
                            continue
                        return last
                    if body is None:
                        return FetchResult("FAILED_HTTP", http_status=status, error_code="RESPONSE_TOO_LARGE",
                                           error_message="Response exceeded size limit", attempts=attempt)
                    return FetchResult(
                        "OK", http_status=200, body=body, content_type=resp.headers.get("Content-Type"),
                        etag=resp.headers.get("ETag"), last_modified=resp.headers.get("Last-Modified"),
                        attempts=attempt)
                finally:
                    close = getattr(resp, "close", None)
                    if close:
                        close()
        finally:
            closer = getattr(session, "close", None)
            if closer:
                closer()
        return last or FetchResult("FAILED_NETWORK", error_code="UNKNOWN", error_message="No attempt made")


def _short(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"

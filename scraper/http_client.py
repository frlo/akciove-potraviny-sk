"""Deterministic stdlib HTTP client with retries and polite headers."""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from typing import Any

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "sk-SK,sk;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
}

_SSL_CONTEXT = ssl.create_default_context()


def fetch_text(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    retries: int = 3,
    backoff: float = 1.5,
) -> str:
    """Fetch URL and return UTF-8 decoded text with retry on transient failures."""
    merged = dict(DEFAULT_HEADERS)
    if headers:
        merged.update(headers)

    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, headers=merged)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CONTEXT) as resp:
                raw = resp.read()
                return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (400, 401, 403, 404, 410):
                raise
            if attempt < retries:
                time.sleep(backoff * attempt)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < retries:
                time.sleep(backoff * attempt)

    assert last_exc is not None
    raise last_exc


def fetch_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    retries: int = 3,
) -> Any:
    """Fetch URL and parse JSON response."""
    h = {"Accept": "application/json"}
    if headers:
        h.update(headers)
    text = fetch_text(url, headers=h, timeout=timeout, retries=retries)
    return json.loads(text)

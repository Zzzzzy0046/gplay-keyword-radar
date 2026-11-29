from __future__ import annotations

import logging
import os
import random
import re
import threading
import time
import urllib.parse
from datetime import date, datetime
from typing import Any

import httpx

from gplay_radar.config import NetworkConfig

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_ABBREV_INSTALLS_RE = re.compile(
    r"^\+?\s*(\d+(?:[.,]\d+)?)\s*(mrd\.?|mio\.?|tsd\.?|mil|mi|jt|rb|mn|k|m|b|مليار|مليون|ألف)\s*\+?$",
    flags=re.IGNORECASE,
)
_INSTALL_MULTIPLIERS: dict[str, int] = {
    "k": 1_000,
    "tsd": 1_000,
    "rb": 1_000,
    "mil": 1_000,
    "ألف": 1_000,
    "m": 1_000_000,
    "mio": 1_000_000,
    "mi": 1_000_000,
    "jt": 1_000_000,
    "mn": 1_000_000,
    "مليون": 1_000_000,
    "b": 1_000_000_000,
    "mrd": 1_000_000_000,
    "مليار": 1_000_000_000,
}


class RequestBudgetExceeded(RuntimeError):
    """Raised when daily HTTP request budget is reached."""


class SchemaChangedError(RuntimeError):
    """Raised when an upstream public payload no longer matches expected schema."""


def parse_installs(installs_str: str | None) -> int | None:
    if not installs_str:
        return None
    cleaned = str(installs_str).strip()
    m = _ABBREV_INSTALLS_RE.match(cleaned)
    if m:
        num_str = m.group(1).replace(",", ".")
        unit = m.group(2).rstrip(".").lower()
        mult = _INSTALL_MULTIPLIERS.get(unit)
        if mult:
            try:
                return int(round(float(num_str) * mult))
            except ValueError:
                pass
    digits = re.sub(r"[^\d]", "", cleaned)
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def parse_released_date(released_str: str | None, ref_date: date | None = None) -> tuple[str | None, int | None]:
    """Parse Google Play released strings like 'May 31, 2017' into (YYYY-MM-DD, age_days)."""
    if not released_str:
        return None, None
    cleaned = str(released_str).strip()
    ref = ref_date or date.today()
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d.%m.%Y", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(cleaned, fmt).date()
            age = max(0, (ref - parsed).days)
            return parsed.isoformat(), age
        except ValueError:
            continue
    return cleaned, None


def ensure_env_proxy(proxy: str | None) -> None:
    """Propagate configured proxy into env vars so urllib-based libraries also use it."""
    if proxy:
        os.environ.setdefault("HTTP_PROXY", proxy)
        os.environ.setdefault("HTTPS_PROXY", proxy)


class ThrottledHttpClient:
    """Shared thread-safe throttled HTTP client with per-host jitter, retry/backoff, and daily budget."""

    def __init__(self, network_cfg: NetworkConfig, proxy: str | None = None) -> None:
        self.cfg = network_cfg
        self.proxy = proxy
        self.requests_used = 0
        self._lock = threading.Lock()
        self._last_request_by_host: dict[str, float] = {}
        ensure_env_proxy(proxy)
        client_kwargs: dict[str, Any] = {
            "headers": dict(DEFAULT_HEADERS),
            "timeout": network_cfg.timeout_seconds,
            "follow_redirects": True,
        }
        if proxy:
            client_kwargs["proxy"] = proxy
        self._client = httpx.Client(**client_kwargs)

    @property
    def remaining_budget(self) -> int:
        with self._lock:
            return max(0, self.cfg.daily_request_budget - self.requests_used)

    def has_budget(self, count: int = 1) -> bool:
        with self._lock:
            return (self.requests_used + count) <= self.cfg.daily_request_budget

    def wait_slot(
        self,
        consume_budget: bool = True,
        *,
        host: str = "play.google.com",
        min_delay: float | None = None,
        max_delay: float | None = None,
    ) -> None:
        lo = self.cfg.min_delay_seconds if min_delay is None else min_delay
        hi = self.cfg.max_delay_seconds if max_delay is None else max_delay
        sleep_for = 0.0
        with self._lock:
            if consume_budget:
                if self.requests_used >= self.cfg.daily_request_budget:
                    raise RequestBudgetExceeded(
                        f"Daily request budget ({self.cfg.daily_request_budget}) reached."
                    )
                self.requests_used += 1

            now = time.monotonic()
            last_ts = self._last_request_by_host.get(host, 0.0)
            if last_ts > 0 and hi > 0:
                delay = random.uniform(lo, max(lo, hi))
                target_ts = last_ts + delay
                if target_ts > now:
                    sleep_for = target_ts - now
                    self._last_request_by_host[host] = target_ts
                else:
                    self._last_request_by_host[host] = now
            else:
                self._last_request_by_host[host] = now

        if sleep_for > 0:
            time.sleep(sleep_for)

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        extra_headers: dict[str, str] | None = None,
        client: httpx.Client | None = None,
        allow_429_no_retry: bool = False,
        min_delay: float | None = None,
        max_delay: float | None = None,
    ) -> httpx.Response:
        active_client = client or self._client
        merged_headers = dict(headers or {})
        if extra_headers:
            merged_headers.update(extra_headers)
        host = urllib.parse.urlparse(url).netloc or "play.google.com"

        last_err: Exception | None = None
        for attempt in range(self.cfg.max_retries + 1):
            self.wait_slot(consume_budget=True, host=host, min_delay=min_delay, max_delay=max_delay)
            try:
                resp = active_client.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    headers=merged_headers or None,
                )
                if resp.status_code == 429:
                    if allow_429_no_retry or attempt >= self.cfg.max_retries:
                        return resp
                    backoff = (2 ** attempt) * 2.0 + random.uniform(0.5, 1.5)
                    logger.warning("HTTP 429 on %s; backing off %.1fs (attempt %d)", url, backoff, attempt + 1)
                    time.sleep(backoff)
                    continue
                if resp.status_code >= 500 and attempt < self.cfg.max_retries:
                    backoff = (2 ** attempt) * 1.2 + random.uniform(0.2, 0.8)
                    logger.warning("HTTP %d on %s; retrying in %.1fs", resp.status_code, url, backoff)
                    time.sleep(backoff)
                    continue
                return resp
            except httpx.HTTPError as exc:
                last_err = exc
                if attempt >= self.cfg.max_retries:
                    raise
                backoff = (2 ** attempt) * 1.2 + random.uniform(0.2, 0.8)
                logger.warning("Network error on %s (%s); retrying in %.1fs", url, exc, backoff)
                time.sleep(backoff)
        if last_err:
            raise last_err
        raise RuntimeError(f"Unexpected request failure for {url}")

    def close(self) -> None:
        self._client.close()

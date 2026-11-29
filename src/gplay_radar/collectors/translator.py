from __future__ import annotations

import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

GOOGLE_TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"
_HAS_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def contains_chinese(text: str) -> bool:
    return bool(_HAS_CJK_RE.search(text or ""))


def _parse_translate_response(data: Any) -> str:
    if not isinstance(data, list) or not data or not isinstance(data[0], list):
        return ""
    parts = [str(seg[0]) for seg in data[0] if isinstance(seg, list) and seg and seg[0]]
    return "".join(parts).strip()


class KeywordTranslator:
    """Zero-cost public Google Translate gloss fetcher with graceful silent fallback."""

    def __init__(self, proxy: str | None = None, timeout_seconds: float = 8.0) -> None:
        kwargs: dict[str, Any] = {
            "timeout": timeout_seconds,
            "follow_redirects": True,
            "headers": {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                )
            },
        }
        if proxy:
            kwargs["proxy"] = proxy
        self._client = httpx.Client(**kwargs)
        self._disabled = False

    def translate_one(self, text: str, src_lang: str = "auto") -> str:
        cleaned = (text or "").strip()
        if not cleaned or self._disabled or contains_chinese(cleaned):
            return cleaned if contains_chinese(cleaned) else ""
        try:
            resp = self._client.get(
                GOOGLE_TRANSLATE_URL,
                params={
                    "client": "gtx",
                    "sl": src_lang or "auto",
                    "tl": "zh-CN",
                    "dt": "t",
                    "q": cleaned,
                },
            )
            if resp.status_code == 429:
                self._disabled = True
                logger.warning("Keyword translator hit HTTP 429; disabling for remainder of run.")
                return ""
            if resp.status_code != 200:
                return ""
            zh = _parse_translate_response(resp.json())
            return "" if zh.lower() == cleaned.lower() else zh
        except Exception as exc:
            logger.debug("Keyword translation skipped for %r: %s", cleaned, exc)
            return ""

    def translate_batch(
        self,
        keywords: list[str],
        src_lang: str = "auto",
        *,
        chunk_size: int = 20,
    ) -> dict[str, str]:
        """Translate a list of keywords in compact newline-joined batches (1 req per ~20 terms)."""
        results: dict[str, str] = {}
        if self._disabled or not keywords:
            return results

        pending: list[str] = []
        seen: set[str] = set()
        for kw in keywords:
            k = (kw or "").strip()
            if not k or k in seen:
                continue
            seen.add(k)
            if contains_chinese(k):
                results[k] = k
            else:
                pending.append(k)

        for i in range(0, len(pending), chunk_size):
            if self._disabled:
                break
            chunk = pending[i : i + chunk_size]
            joined = "\n".join(chunk)
            try:
                resp = self._client.get(
                    GOOGLE_TRANSLATE_URL,
                    params={
                        "client": "gtx",
                        "sl": src_lang or "auto",
                        "tl": "zh-CN",
                        "dt": "t",
                        "q": joined,
                    },
                )
                if resp.status_code == 429:
                    self._disabled = True
                    logger.warning("Keyword translator batch hit HTTP 429; skipping remaining.")
                    break
                if resp.status_code != 200:
                    continue
                translated_block = _parse_translate_response(resp.json())
                lines = [ln.strip() for ln in translated_block.splitlines() if ln.strip()]
                if len(lines) == len(chunk):
                    for orig, zh in zip(chunk, lines):
                        if zh and zh.lower() != orig.lower() and contains_chinese(zh):
                            results[orig] = zh
                        else:
                            # Retry single item with auto language detection if batch returned non-Chinese
                            fallback = self.translate_one(orig, src_lang="auto")
                            if fallback and contains_chinese(fallback):
                                results[orig] = fallback
                else:
                    # Fallback per-item only when batch line counts diverge
                    for orig in chunk:
                        zh = self.translate_one(orig, src_lang="auto")
                        if zh and contains_chinese(zh):
                            results[orig] = zh
            except Exception as exc:
                logger.debug("Batch keyword translation skipped: %s", exc)
                continue

        return results

    def close(self) -> None:
        self._client.close()

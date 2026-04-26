from __future__ import annotations

from collections import deque
from urllib.parse import urldefrag, urlparse


def normalize_url(url: str) -> str:
    # Drop fragments so the same page isn't treated as multiple URLs.
    url, _frag = urldefrag(url)
    return url


def same_domain(url1: str, url2: str) -> bool:
    return urlparse(url1).netloc == urlparse(url2).netloc


def crawl(
    seed_url: str,
    fetch_func,
    extract_func,
    on_item,
    max_pages: int = 20,
    same_host_only: bool = True,
):
    seed_url = normalize_url(seed_url)

    q: deque[str] = deque([seed_url])
    seen: set[str] = {seed_url}
    pages_written = 0

    while q and pages_written < max_pages:
        url = q.popleft()

        result = fetch_func(url)
        item = extract_func(result.text, result.url)

        # Attach some fetch metadata
        item["fetch"] = {
            "final_url": result.url,
            "status_code": result.status_code,
            "content_type": result.content_type,
            "strategy_used": getattr(result, "strategy_used", None),
            "browser_engine": getattr(result, "browser_engine", None),
            "strategy_note": getattr(result, "strategy_note", None),
        }

        on_item(item)
        pages_written += 1

        for link in item.get("links", []):
            link = normalize_url(link)
            if link in seen:
                continue
            if same_host_only and not same_domain(seed_url, link):
                continue
            seen.add(link)
            q.append(link)

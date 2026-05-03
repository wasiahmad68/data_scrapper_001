from __future__ import annotations

from collections import deque
from urllib.parse import urljoin
from urllib.parse import urldefrag, urlparse


def normalize_url(url: str) -> str:
    # Drop fragments so the same page isn't treated as multiple URLs.
    url, _frag = urldefrag(url)
    return url


def same_domain(url1: str, url2: str) -> bool:
    return urlparse(url1).netloc == urlparse(url2).netloc


def _norm_ws(s: str) -> str:
    return " ".join((s or "").split())


def find_next_url(html: str, base_url: str) -> str | None:
    """
    Best-effort pagination detector.

    Looks for (in order):
    - <link rel="next" href="...">
    - <a rel="next" href="...">
    - common "Next" pagination anchors (text/aria-label/class heuristics)
    """
    try:
        from bs4 import BeautifulSoup  # type: ignore
    except Exception:
        return None

    soup = BeautifulSoup(html or "", "lxml")

    # 1) <link rel="next" href="...">
    link_tag = soup.find("link", attrs={"rel": lambda v: v and "next" in (v if isinstance(v, list) else [v])})
    if link_tag and link_tag.get("href"):
        return urljoin(base_url, link_tag.get("href"))

    # 2) <a rel="next" href="...">
    a_tag = soup.find("a", attrs={"rel": lambda v: v and "next" in (v if isinstance(v, list) else [v])})
    if a_tag and a_tag.get("href"):
        return urljoin(base_url, a_tag.get("href"))

    # 3) Heuristics for "Next" buttons/links
    candidates: list[tuple[int, str]] = []
    for a in soup.find_all("a"):
        href = a.get("href")
        if not href:
            continue

        text = _norm_ws(a.get_text(" ", strip=True)).lower()
        aria = _norm_ws(a.get("aria-label", "")).lower()
        title = _norm_ws(a.get("title", "")).lower()
        cls = " ".join(a.get("class", [])).lower() if isinstance(a.get("class", []), list) else str(a.get("class", "")).lower()

        score = 0
        if text in {"next", "next >", ">", "›", "»"} or text.startswith("next"):
            score += 4
        if "next" in aria or "next" in title:
            score += 3
        if "next" in cls:
            score += 2
        parent = a.parent
        if parent and getattr(parent, "name", "") in {"li", "nav"}:
            parent_cls = " ".join(parent.get("class", [])).lower() if hasattr(parent, "get") else ""
            if "pagination" in parent_cls or "pager" in parent_cls or "next" in parent_cls:
                score += 1

        if score > 0:
            candidates.append((score, urljoin(base_url, href)))

    if not candidates:
        return None

    candidates.sort(key=lambda t: t[0], reverse=True)
    return candidates[0][1]


def crawl_next(
    seed_url: str,
    fetch_func,
    extract_func,
    on_item,
    max_pages: int = 20,
    same_host_only: bool = True,
):
    """
    Crawl only the pagination chain by repeatedly following the detected "Next" URL.
    """
    seed_url = normalize_url(seed_url)

    current = seed_url
    seen: set[str] = set()
    pages_written = 0

    while current and pages_written < max_pages:
        current = normalize_url(current)
        if current in seen:
            break
        if same_host_only and not same_domain(seed_url, current):
            break

        seen.add(current)

        result = fetch_func(current)
        item = extract_func(result.text, result.url)

        item["fetch"] = {
            "final_url": result.url,
            "status_code": result.status_code,
            "content_type": result.content_type,
            "strategy_used": getattr(result, "strategy_used", None),
            "browser_engine": getattr(result, "browser_engine", None),
            "strategy_note": getattr(result, "strategy_note", None),
        }
        item["pagination"] = {"next_url": find_next_url(result.text, result.url)}

        on_item(item)
        pages_written += 1

        current = item["pagination"]["next_url"]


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

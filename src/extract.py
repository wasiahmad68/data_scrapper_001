from __future__ import annotations

from bs4 import BeautifulSoup
from urllib.parse import urljoin


def extract_page(html: str, base_url: str, *, include_html: bool = False) -> dict:
    soup = BeautifulSoup(html, "lxml")

    title = soup.title.get_text(strip=True) if soup.title else None

    # Very generic visible text extraction.
    text = " ".join(soup.get_text(" ", strip=True).split())

    links: list[str] = []
    for a in soup.select("a[href]"):
        href = a.get("href")
        if not href:
            continue
        abs_url = urljoin(base_url, href)
        links.append(abs_url)

    # de-dupe while preserving order
    seen: set[str] = set()
    unique_links: list[str] = []
    for u in links:
        if u in seen:
            continue
        seen.add(u)
        unique_links.append(u)

    item = {
        "url": base_url,
        "title": title,
        "text": text,
        "links": unique_links,
    }

    if include_html:
        item["html"] = html

    return item

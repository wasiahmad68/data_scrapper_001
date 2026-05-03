from __future__ import annotations

import argparse

from pathlib import Path

from src.crawl import crawl, crawl_next
from src.extract import extract_page
from src.fetcher import Fetcher
from src.md import html_to_markdown
from src.store import JsonlStore


def main() -> int:
    p = argparse.ArgumentParser(description="Generic URL scraper/crawler")
    p.add_argument("url", help="Seed URL to scrape/crawl")
    p.add_argument("--out", default="data/output.jsonl", help="Output JSONL file")
    p.add_argument(
        "--md-out",
        default=None,
        help="Optional path to write the fetched page HTML as Markdown (single-page mode only)",
    )
    p.add_argument(
        "--md-dir",
        default=None,
        help="Optional directory to write Markdown per page (crawl modes). Files are named 0001.md, 0002.md, ...",
    )
    p.add_argument(
        "--max-pages",
        "--limit-pages",
        "-n",
        dest="max_pages",
        type=int,
        default=10,
        help="Max pages to extract (crawl modes). Alias: --limit-pages, -n",
    )
    p.add_argument("--no-crawl", action="store_true", help="Only scrape the single URL")
    p.add_argument(
        "--follow-next",
        action="store_true",
        help="Crawl only the pagination chain by following the detected 'Next' link",
    )
    p.add_argument("--delay", type=float, default=0.0, help="Delay between requests (seconds)")
    p.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Request timeout in seconds (increase for slow sites)",
    )
    p.add_argument(
        "--strategy",
        choices=["auto", "http", "http2", "browser"],
        default="auto",
        help="Fetch strategy. Use 'browser' for bot-protected/JS sites.",
    )
    p.add_argument(
        "--headful",
        action="store_true",
        help="Run the browser in non-headless mode (sometimes helps with bot checks)",
    )
    p.add_argument(
        "--browser-engines",
        default="chromium,firefox",
        help="Comma-separated Playwright engines to try for browser strategy (e.g. 'chromium,firefox,webkit')",
    )
    p.add_argument(
        "--browser-disable-http2",
        action="store_true",
        help="Try to disable HTTP/2 for Chromium (useful for ERR_HTTP2_PROTOCOL_ERROR)",
    )
    p.add_argument(
        "--browser-channel",
        default=None,
        help="For Chromium: use installed browser channel 'chrome' or 'msedge' to match your normal browser",
    )
    p.add_argument(
        "--browser-user-data-dir",
        default=None,
        help="For Chromium: persistent user data dir (helps behave like a real browser profile). Example: data/pw-profile",
    )
    p.add_argument(
        "--browser-storage-state",
        default=None,
        help="Path to Playwright storage_state.json to load (cookies/localStorage) before navigation",
    )
    p.add_argument(
        "--browser-save-storage-state",
        default=None,
        help="Path to write Playwright storage_state.json after navigation",
    )
    p.add_argument(
        "--proxy",
        default=None,
        help="Optional proxy URL (applies to httpx + Playwright). Example: http://127.0.0.1:8080",
    )
    p.add_argument(
        "--verbose",
        action="store_true",
        help="Print each strategy attempt to the terminal",
    )
    p.add_argument(
        "--include-html",
        action="store_true",
        help="Include raw HTML in JSONL output (can be large). Auto-enabled when --md-dir is set.",
    )
    args = p.parse_args()

    engines = [e.strip() for e in args.browser_engines.split(",") if e.strip()]

    fetcher = Fetcher(
        timeout=args.timeout,
        delay_s=args.delay,
        strategy=args.strategy,
        browser_headless=not args.headful,
        browser_engines=engines,
        browser_disable_http2_for_chromium=args.browser_disable_http2,
        proxy=args.proxy,
        browser_channel=args.browser_channel,
        browser_user_data_dir=args.browser_user_data_dir,
        browser_storage_state=args.browser_storage_state,
        browser_save_storage_state=args.browser_save_storage_state,
        verbose=args.verbose,
    )
    store = JsonlStore(args.out)
    include_html = bool(args.include_html or args.md_dir)

    if args.no_crawl:
        result = fetcher.get(args.url)

        if args.md_out:
            md_path = Path(args.md_out)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(html_to_markdown(result.text), encoding="utf-8")

        item = extract_page(result.text, result.url, include_html=include_html)
        item["fetch"] = {
            "final_url": result.url,
            "status_code": result.status_code,
            "content_type": result.content_type,
            "strategy_used": result.strategy_used,
            "browser_engine": getattr(result, "browser_engine", None),
            "strategy_note": getattr(result, "strategy_note", None),
        }
        store.write(item)
        extra = f", markdown={args.md_out}" if args.md_out else ""
        note = f" note={result.strategy_note}" if getattr(result, "strategy_note", None) else ""
        print(f"Wrote 1 page to {args.out} (strategy={result.strategy_used}{note}{extra})")
        return 0

    pages = 0
    md_dir: Path | None = Path(args.md_dir) if args.md_dir else None
    if md_dir:
        md_dir.mkdir(parents=True, exist_ok=True)

    def on_item(item: dict) -> None:
        nonlocal pages
        pages += 1
        store.write(item)
        if md_dir and item.get("html"):
            (md_dir / f"{pages:04d}.md").write_text(html_to_markdown(item["html"]), encoding="utf-8")
        print(f"[{pages}] {item.get('url')} ({len(item.get('links', []))} links)")

    if args.follow_next:
        crawl_next(
            seed_url=args.url,
            fetch_func=fetcher.get,
            extract_func=lambda html, url: extract_page(html, url, include_html=include_html),
            on_item=on_item,
            max_pages=args.max_pages,
            same_host_only=True,
        )
    else:
        crawl(
            seed_url=args.url,
            fetch_func=fetcher.get,
            extract_func=lambda html, url: extract_page(html, url, include_html=include_html),
            on_item=on_item,
            max_pages=args.max_pages,
            same_host_only=True,
        )

    print(f"Done. Wrote {pages} pages to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

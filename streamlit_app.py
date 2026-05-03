from __future__ import annotations

import io
import json
import time
import zipfile
from dataclasses import asdict
from pathlib import Path

import streamlit as st

from src.crawl import crawl, crawl_next
from src.extract import extract_page
from src.fetcher import Fetcher
from src.md import html_to_markdown


def _jsonl_bytes(items: list[dict]) -> bytes:
    buf = io.StringIO()
    for item in items:
        buf.write(json.dumps(item, ensure_ascii=False))
        buf.write("\n")
    return buf.getvalue().encode("utf-8")


def _zip_bytes(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, mode="w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    return out.getvalue()


def main() -> None:
    st.set_page_config(page_title="Generic Scraper UI", layout="wide")
    st.title("Generic Scraper (HTTP + Browser Fallback)")

    with st.sidebar:
        st.header("Input")
        url = st.text_input("URL", value="https://www.scrapethissite.com/pages/")

        mode = st.selectbox("Mode", ["Single page", "Crawl (same-host)", "Pagination (follow Next)"])
        max_pages = st.number_input("Max pages", min_value=1, max_value=500, value=3, step=1)

        st.header("Fetch")
        strategy = st.selectbox("Strategy", ["auto", "http", "http2", "browser"], index=0)
        timeout_s = st.number_input("Timeout (seconds)", min_value=5, max_value=300, value=60, step=5)
        delay_s = st.number_input("Delay between requests (seconds)", min_value=0.0, max_value=30.0, value=0.0, step=0.5)

        st.subheader("Browser options")
        headful = st.checkbox("Headful", value=False, help="Run browser non-headless (may help on some sites).")
        browser_channel = st.selectbox("Channel", [None, "chrome", "msedge"], index=0)
        engines = st.multiselect("Engines", ["chromium", "firefox", "webkit"], default=["chromium", "firefox"])
        browser_user_data_dir = st.text_input("User data dir (optional)", value="")

        st.subheader("Output")
        write_md = st.checkbox("Create Markdown for each page", value=True)
        save_to_data = st.checkbox("Also save outputs under ./data", value=False)
        base_name = st.text_input("File base name", value="run")

        run = st.button("Run", type="primary")

    if not run:
        st.caption("Configure options in the sidebar, then click Run.")
        return

    if not url.strip():
        st.error("Please provide a URL.")
        return

    fetcher = Fetcher(
        timeout=float(timeout_s),
        delay_s=float(delay_s),
        strategy=strategy,  # type: ignore[arg-type]
        browser_headless=not headful,
        browser_engines=[e.strip() for e in engines if e.strip()] or ["chromium"],
        browser_channel=browser_channel,
        browser_user_data_dir=(browser_user_data_dir.strip() or None),
        verbose=False,
    )

    items: list[dict] = []
    md_files: dict[str, bytes] = {}

    status = st.status("Running…", expanded=True)
    progress = st.progress(0)
    started = time.time()

    def on_item(item: dict) -> None:
        items.append(item)
        i = len(items)
        progress.progress(min(1.0, i / float(max_pages)))
        status.write(f"[{i}] {item.get('url')}")
        if write_md and item.get("html"):
            md_files[f"{i:04d}.md"] = html_to_markdown(item["html"]).encode("utf-8")

    try:
        if mode == "Single page":
            r = fetcher.get(url)
            item = extract_page(r.text, r.url, include_html=write_md)
            item["fetch"] = asdict(r)
            on_item(item)
        else:
            extract = lambda html, u: extract_page(html, u, include_html=write_md)  # noqa: E731
            if mode == "Pagination (follow Next)":
                crawl_next(
                    seed_url=url,
                    fetch_func=fetcher.get,
                    extract_func=extract,
                    on_item=on_item,
                    max_pages=int(max_pages),
                    same_host_only=True,
                )
            else:
                crawl(
                    seed_url=url,
                    fetch_func=fetcher.get,
                    extract_func=extract,
                    on_item=on_item,
                    max_pages=int(max_pages),
                    same_host_only=True,
                )
    except Exception as e:  # noqa: BLE001
        status.update(label="Failed", state="error", expanded=True)
        st.exception(e)
        return

    elapsed = time.time() - started
    status.update(label=f"Done ({len(items)} pages, {elapsed:.1f}s)", state="complete", expanded=False)

    st.subheader("Results")
    st.write({"pages": len(items), "elapsed_s": round(elapsed, 2)})

    cols = st.columns(2)
    with cols[0]:
        st.download_button(
            "Download JSONL",
            data=_jsonl_bytes(items),
            file_name=f"{base_name}.jsonl",
            mime="application/jsonl",
        )
    with cols[1]:
        if md_files:
            st.download_button(
                "Download Markdown ZIP",
                data=_zip_bytes(md_files),
                file_name=f"{base_name}-md.zip",
                mime="application/zip",
            )
        else:
            st.caption("Markdown ZIP unavailable (enable Markdown output).")

    st.dataframe(
        [{"url": it.get("url"), "title": it.get("title")} for it in items],
        use_container_width=True,
        hide_index=True,
    )

    with st.expander("First page text preview"):
        if items:
            st.write(items[0].get("text") or "")

    if save_to_data:
        data_dir = Path("data")
        data_dir.mkdir(parents=True, exist_ok=True)

        out_jsonl = data_dir / f"{base_name}.jsonl"
        out_jsonl.write_bytes(_jsonl_bytes(items))

        if md_files:
            md_dir = data_dir / f"{base_name}-md"
            md_dir.mkdir(parents=True, exist_ok=True)
            for name, content in md_files.items():
                (md_dir / name).write_bytes(content)

        st.success(f"Saved to {out_jsonl} (and markdown dir if enabled).")


if __name__ == "__main__":
    main()


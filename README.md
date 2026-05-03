# Generic Scraper (HTTP + Browser Fallback)

A small Python scraping setup that can fetch **almost any link** by trying multiple strategies in order:

1. **HTTP/2** via `httpx`
2. **HTTP/1.1** via `httpx`
3. **Real browser** via **Playwright** (Chromium/Firefox), with extra fallbacks:
   - tries installed Chrome/Edge channels (optional)
   - optional persistent profile directory (cookies/session)
   - tries different `wait_until` modes

It extracts:
- page title
- page text (very generic)
- all page links (`<a href=...>`) normalized to absolute URLs

It can also export the fetched HTML as **Markdown**.

> Note: Always ensure you have permission to scrape a website and respect its Terms of Service and rate limits.

---

## Quickstart

### 1) Install dependencies

```powershell
python -m pip install -r requirements.txt
```

### Streamlit UI (optional)

Run a simple web UI for the scraper:

```powershell
streamlit run streamlit_app.py
```

### 2) Install Playwright browser (Chromium)

```powershell
python -m playwright install chromium
```

(You can also install more engines if needed: `python -m playwright install`)

---

## Usage

### Show all flags

```powershell
python -m src.main --help
```

### Scrape a single page (no crawling)

```powershell
python -m src.main "https://example.com" --no-crawl --out data/page.jsonl
```

### Scrape a single page + write Markdown

```powershell
python -m src.main "https://example.com" --no-crawl --out data/page.jsonl --md-out data/page.md
```

### Crawl a site (same-domain)

```powershell
python -m src.main "https://example.com" --max-pages 25 --out data/crawl.jsonl
```

### Crawl pagination only ("Next" pages)

Follows the detected **Next** link (instead of crawling every on-site link):

```powershell
python -m src.main "https://www.sec.gov/newsroom/press-releases" --follow-next --max-pages 10 --out data/sec.jsonl
```

You can also use the alias `--limit-pages` (or `-n`) for quick testing:

```powershell
python -m src.main "https://www.sec.gov/newsroom/press-releases" --follow-next -n 3 --out data/sec.jsonl
```

Optionally also write per-page Markdown:

```powershell
python -m src.main "https://www.sec.gov/newsroom/press-releases" --follow-next --max-pages 10 --out data/sec.jsonl --md-dir data/sec-md
```

---

## Fetch strategies

Choose a strategy with `--strategy`:

- `auto` (default)
  - tries `http2` → `http` → `browser`

- `http`
  - plain HTTP/1.1 using `httpx`

- `http2`
  - HTTP/2 using `httpx` + `h2`

- `browser`
  - Playwright real browser fetch (best for bot-protected or JS-rendered sites)

### See which strategy is being tried

Use `--verbose` to print each attempt:

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy auto --verbose --timeout 60 --out data/dfat.jsonl
```

---

## Browser options (Playwright)

These flags help when a site opens in your normal browser but fails in scripts.

### Use installed Chrome or Edge (recommended for Akamai/Cloudflare sites)

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy browser --verbose \
  --browser-channel chrome \
  --out data/dfat.jsonl
```

Supported channels:
- `chrome`
- `msedge`

### Use a persistent browser profile (keeps cookies/session)

This often makes automation behave closer to a normal user session.

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy browser --verbose \
  --browser-channel chrome \
  --browser-user-data-dir data/pw-profile \
  --out data/dfat.jsonl --md-out data/dfat.md
```

### Save/load storage state (cookies)

Save cookies after a successful run:

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy browser \
  --browser-channel chrome \
  --browser-save-storage-state data/storage_state.json \
  --out data/dfat.jsonl
```

Reuse cookies next time:

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy browser \
  --browser-channel chrome \
  --browser-storage-state data/storage_state.json \
  --out data/dfat.jsonl
```

### Headful mode

If a site behaves differently in headless mode:

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy browser --headful --out data/dfat.jsonl
```

### Proxy support

If your network requires a proxy or you want to route traffic:

```powershell
python -m src.main "https://www.dfat.gov.au/news" --no-crawl --strategy auto --proxy "http://127.0.0.1:8080" --out data/dfat.jsonl
```

---

## Output format

Results are written as JSON Lines (`.jsonl`), one object per page:

- `url`: final URL
- `title`: page title
- `text`: extracted text (generic)
- `links`: list of absolute URLs from `<a href>` tags
- `fetch`: metadata about how it was fetched
  - `final_url`, `status_code`, `content_type`
  - `strategy_used` (http/http2/browser)
  - `browser_engine` (if browser)
  - `strategy_note` (details of the successful browser attempt)

---

## Troubleshooting

### Site opens in Chrome but fails in scripts

Try:
1. `--strategy browser`
2. `--browser-channel chrome` (or `msedge`)
3. `--browser-user-data-dir data/pw-profile`
4. `--headful`
5. `--proxy ...` (if you are on a proxy network)

Enable logs:

```powershell
python -m src.main "URL" --no-crawl --strategy auto --verbose
```

---

## Notes

- This is a generic extractor; for best results you often want site-specific parsing.
- Respect robots.txt, ToS, and rate limits.

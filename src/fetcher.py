from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal, Optional

import httpx


DEFAULT_BROWSERLIKE_HEADERS = {
    # A realistic UA helps with simple bot checks.
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Upgrade-Insecure-Requests": "1",
}


Strategy = Literal["auto", "http", "http2", "browser"]


@dataclass
class FetchResult:
    url: str
    status_code: int
    content_type: Optional[str]
    text: str
    strategy_used: Strategy
    browser_engine: Optional[str] = None
    strategy_note: Optional[str] = None


class Fetcher:
    """Fetcher with multiple strategies.

    Strategies:
    - http:    plain HTTP/1.1 via httpx
    - http2:   httpx with HTTP/2 enabled (helps some CDNs)
    - browser: Playwright/Chromium rendered fetch
    - auto:    try http2 -> http -> browser

    If verbose=True, each attempted strategy is printed to the terminal.
    """

    def __init__(
        self,
        timeout: float = 30.0,
        headers: Optional[dict[str, str]] = None,
        max_retries: int = 2,
        retry_backoff_s: float = 1.0,
        delay_s: float = 0.0,
        strategy: Strategy = "auto",
        browser_headless: bool = True,
        browser_engines: Optional[list[str]] = None,
        browser_disable_http2_for_chromium: bool = False,
        proxy: Optional[str] = None,
        browser_channel: Optional[str] = None,
        browser_user_data_dir: Optional[str] = None,
        browser_storage_state: Optional[str] = None,
        browser_save_storage_state: Optional[str] = None,
        verbose: bool = False,
    ):
        self.timeout = timeout
        self.headers = headers or DEFAULT_BROWSERLIKE_HEADERS
        self.max_retries = max_retries
        self.retry_backoff_s = retry_backoff_s
        self.delay_s = delay_s
        self.strategy = strategy
        self.browser_headless = browser_headless
        self.browser_engines = browser_engines or ["chromium", "firefox"]
        self.browser_disable_http2_for_chromium = browser_disable_http2_for_chromium
        self.proxy = proxy
        self.browser_channel = browser_channel
        self.browser_user_data_dir = browser_user_data_dir
        self.browser_storage_state = browser_storage_state
        self.browser_save_storage_state = browser_save_storage_state
        self.verbose = verbose

    def _log(self, message: str) -> None:
        if not self.verbose:
            return
        print(message, flush=True)

    def _is_probable_block_page(self, html: str) -> bool:
        """Heuristic checks for CDN/WAF block pages.

        This is intentionally simple: if it matches, we treat the fetch as failed
        so the pipeline can fall back to the next strategy.
        """

        hay = (html or "").lower()

        # Akamai / bot manager interstitials
        akamai_markers = [
            "powered and protected by",
            "akamai",
            "/_sec/",
        ]

        # Generic WAF / challenge / access denied markers
        generic_markers = [
            "access denied",
            "request blocked",
            "attention required",
            "verify you are human",
            "enable javascript",
            "captcha",
        ]

        markers = akamai_markers + generic_markers
        return any(m in hay for m in markers)

    def _httpx_get(self, url: str, *, http2: bool) -> FetchResult:
        last_exc: Exception | None = None

        self._log(f"[fetch] trying strategy={'http2' if http2 else 'http'} url={url}")

        for attempt in range(self.max_retries + 1):
            if self.delay_s:
                time.sleep(self.delay_s)

            try:
                with httpx.Client(
                    follow_redirects=True,
                    timeout=self.timeout,
                    headers=self.headers,
                    http2=http2,
                    proxy=self.proxy,
                    trust_env=True,
                ) as client:
                    r = client.get(url)
                    r.raise_for_status()

                    text = r.text
                    if self._is_probable_block_page(text):
                        raise RuntimeError(
                            "Probable block/challenge page detected (will fall back to next strategy)"
                        )

                    return FetchResult(
                        url=str(r.url),
                        status_code=r.status_code,
                        content_type=r.headers.get("content-type"),
                        text=text,
                        strategy_used="http2" if http2 else "http",
                    )
            except Exception as e:  # noqa: BLE001
                last_exc = e
                self._log(
                    f"[fetch] strategy={'http2' if http2 else 'http'} failed (attempt {attempt + 1}/{self.max_retries + 1}): "
                    f"{type(e).__name__}: {e}"
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_backoff_s * (2**attempt))
                else:
                    raise last_exc

        raise RuntimeError("Fetch failed") from last_exc

    def _browser_attempt(
        self,
        url: str,
        *,
        engines: list[str],
        wait_until: str,
        chromium_channel: Optional[str],
        user_data_dir: Optional[str],
        note: str,
    ) -> FetchResult:
        # Lazy import so non-browser users don't pay import cost.
        from src.browser_fetcher import BrowserFetcher  # noqa: WPS433

        bf = BrowserFetcher(
            timeout_s=max(self.timeout, 60.0),
            headless=self.browser_headless,
            user_agent=self.headers.get("User-Agent"),
            wait_until=wait_until,
            disable_http2_for_chromium=self.browser_disable_http2_for_chromium,
            proxy=self.proxy,
            chromium_channel=chromium_channel,
            user_data_dir=user_data_dir,
            storage_state_path=self.browser_storage_state,
            save_storage_state_path=self.browser_save_storage_state,
        )

        r = bf.get(url, engines=engines)

        if self._is_probable_block_page(r.html):
            raise RuntimeError(
                f"Probable block/challenge page detected in browser mode ({note})"
            )

        return FetchResult(
            url=r.url,
            status_code=r.status_code,
            content_type=r.content_type,
            text=r.html,
            strategy_used="browser",
            browser_engine=r.engine,
            strategy_note=note,
        )

    def _browser_get(self, url: str) -> FetchResult:
        """Browser strategy with internal fallbacks.

        We try multiple browser configurations because CDNs/bot systems often
        behave differently depending on:
        - installed Chrome/Edge channel vs bundled Playwright Chromium
        - persistent profile vs fresh profile
        - navigation wait condition
        """

        last_exc: Exception | None = None

        # If the user explicitly provided a channel, try only that (plus fallback waits).
        if self.browser_channel:
            channels_to_try: list[Optional[str]] = [self.browser_channel]
        else:
            # Try installed browsers first; then fallback to Playwright's bundled Chromium.
            channels_to_try = ["chrome", "msedge", None]

        # Preserve order, remove duplicates
        uniq_channels: list[Optional[str]] = []
        for c in channels_to_try:
            if c in uniq_channels:
                continue
            uniq_channels.append(c)

        wait_modes = ["domcontentloaded", "load"]

        # 1) Chromium (optionally with installed channel), optionally with persistent profile
        for chan in uniq_channels:
            for wait_until in wait_modes:
                note = f"engine=chromium channel={chan or 'playwright'} wait={wait_until}"
                if self.browser_user_data_dir:
                    note += f" persistent={self.browser_user_data_dir}"

                self._log(f"[fetch] trying strategy=browser {note} url={url}")

                try:
                    return self._browser_attempt(
                        url,
                        engines=["chromium"],
                        wait_until=wait_until,
                        chromium_channel=chan,
                        user_data_dir=self.browser_user_data_dir,
                        note=note,
                    )
                except Exception as e:  # noqa: BLE001
                    last_exc = e
                    self._log(f"[fetch] browser attempt failed: {note}: {type(e).__name__}: {e}")

        # 2) Other engines (firefox/webkit) without channels/persistent contexts
        for engine in self.browser_engines:
            if engine == "chromium":
                continue
            for wait_until in wait_modes:
                note = f"engine={engine} wait={wait_until}"
                self._log(f"[fetch] trying strategy=browser {note} url={url}")
                try:
                    return self._browser_attempt(
                        url,
                        engines=[engine],
                        wait_until=wait_until,
                        chromium_channel=None,
                        user_data_dir=None,
                        note=note,
                    )
                except Exception as e:  # noqa: BLE001
                    last_exc = e
                    self._log(f"[fetch] browser attempt failed: {note}: {type(e).__name__}: {e}")

        raise RuntimeError("Browser strategy failed") from last_exc

    def get(self, url: str) -> FetchResult:
        # If user pins a strategy, just run it.
        if self.strategy == "http":
            return self._httpx_get(url, http2=False)
        if self.strategy == "http2":
            return self._httpx_get(url, http2=True)
        if self.strategy == "browser":
            return self._browser_get(url)

        # auto: try a pipeline of strategies, escalating from lightest to heaviest
        last_exc: Exception | None = None

        pipeline = [
            ("http2", lambda: self._httpx_get(url, http2=True)),
            ("http", lambda: self._httpx_get(url, http2=False)),
            ("browser", lambda: self._browser_get(url)),
        ]

        for name, fn in pipeline:
            try:
                self._log(f"[fetch] pipeline step start: {name}")
                r = fn()
                # Ensure the high-level label is consistent with what we attempted
                if r.strategy_used == "browser" and not r.strategy_note:
                    r.strategy_note = f"pipeline={name}"
                self._log(
                    f"[fetch] pipeline step success: {name} -> strategy_used={r.strategy_used} "
                    f"engine={r.browser_engine} note={r.strategy_note}"
                )
                return r
            except Exception as e:  # noqa: BLE001
                last_exc = e
                self._log(f"[fetch] pipeline step failed: {name}: {type(e).__name__}: {e}")
                continue

        raise RuntimeError("All fetch strategies failed") from last_exc

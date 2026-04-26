from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright


@dataclass
class BrowserFetchResult:
    url: str
    status_code: int
    content_type: Optional[str]
    html: str
    engine: str


class BrowserFetcher:
    """Fetch rendered HTML using a real browser (Playwright).

    Intended as a *fallback strategy* when plain HTTP clients fail due to:
    - JS-rendered pages
    - bot / TLS fingerprinting / CDN blocks

    Notes:
    - We default to wait_until='domcontentloaded' (not 'networkidle') to avoid
      hanging on pages with long-polling/analytics.
    """

    def __init__(
        self,
        timeout_s: float = 60.0,
        headless: bool = True,
        user_agent: Optional[str] = None,
        wait_until: str = "domcontentloaded",
        disable_http2_for_chromium: bool = False,
        proxy: Optional[str] = None,
        chromium_channel: Optional[str] = None,
        user_data_dir: Optional[str] = None,
        storage_state_path: Optional[str] = None,
        save_storage_state_path: Optional[str] = None,
    ):
        self.timeout_ms = int(timeout_s * 1000)
        self.headless = headless
        self.user_agent = user_agent
        self.wait_until = wait_until
        self.disable_http2_for_chromium = disable_http2_for_chromium
        self.proxy = proxy
        self.chromium_channel = chromium_channel
        self.user_data_dir = user_data_dir
        self.storage_state_path = storage_state_path
        self.save_storage_state_path = save_storage_state_path

    def get(self, url: str, *, engines: Optional[Iterable[str]] = None) -> BrowserFetchResult:
        engines = list(engines or ["chromium", "firefox"])  # webkit is optional

        last_exc: Exception | None = None

        with sync_playwright() as p:
            for engine in engines:
                browser = None
                context = None
                try:
                    browser_type = getattr(p, engine)

                    launch_args = [
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-quic",
                    ]
                    if engine == "chromium" and self.disable_http2_for_chromium:
                        # This flag may or may not be honored depending on Chromium,
                        # but it is harmless to try when hitting ERR_HTTP2_PROTOCOL_ERROR.
                        launch_args.append("--disable-http2")

                    launch_kwargs = {"headless": self.headless, "args": launch_args}
                    if self.proxy:
                        # Example: http://user:pass@host:port or http://host:port
                        launch_kwargs["proxy"] = {"server": self.proxy}

                    # For Chromium, you can launch installed Chrome/Edge to match your
                    # normal browser more closely.
                    if engine == "chromium" and self.chromium_channel:
                        launch_kwargs["channel"] = self.chromium_channel

                    context_kwargs = {
                        "user_agent": self.user_agent,
                        "locale": "en-US",
                        "viewport": {"width": 1366, "height": 768},
                        "ignore_https_errors": False,
                    }
                    if self.storage_state_path:
                        context_kwargs["storage_state"] = self.storage_state_path

                    # If user_data_dir is provided (Chromium only), use a persistent context.
                    if engine == "chromium" and self.user_data_dir:
                        udd = str(Path(self.user_data_dir))
                        context = browser_type.launch_persistent_context(udd, **launch_kwargs, **context_kwargs)
                    else:
                        browser = browser_type.launch(**launch_kwargs)
                        context = browser.new_context(**context_kwargs)

                    context.set_extra_http_headers(
                        {
                            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                            "Accept-Language": "en-US,en;q=0.9",
                            "Upgrade-Insecure-Requests": "1",
                        }
                    )

                    page = context.new_page()

                    # Speed: block heavy resources (images, fonts, media)
                    def _route_handler(route):
                        rtype = route.request.resource_type
                        if rtype in ("image", "media", "font"):
                            return route.abort()
                        return route.continue_()

                    page.route("**/*", _route_handler)

                    response = page.goto(url, wait_until=self.wait_until, timeout=self.timeout_ms)

                    final_url = page.url
                    status_code = response.status if response is not None else 0
                    headers = response.headers if response is not None else {}
                    content_type = headers.get("content-type")

                    html = page.content()

                    if self.save_storage_state_path:
                        Path(self.save_storage_state_path).parent.mkdir(parents=True, exist_ok=True)
                        context.storage_state(path=self.save_storage_state_path)

                    return BrowserFetchResult(
                        url=final_url,
                        status_code=status_code,
                        content_type=content_type,
                        html=html,
                        engine=engine,
                    )
                except PlaywrightError as e:
                    last_exc = e
                except Exception as e:  # noqa: BLE001
                    last_exc = e
                finally:
                    try:
                        if context is not None:
                            context.close()
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        if browser is not None:
                            browser.close()
                    except Exception:  # noqa: BLE001
                        pass

        raise RuntimeError(
            f"Browser fetch failed for all engines={engines}. Last error: {last_exc}"
        )

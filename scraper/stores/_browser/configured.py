"""Shared browser-rendered HTML flow for declarative product-card stores."""

import asyncio
import logging
from urllib.parse import urljoin, urlsplit

import db
from scraper.base import Storefront, StoreScraper
from scraper.categories import is_outlet_category, slugify

from .._http import HTTPStorefront, ListingPage
from .._http.configured import CSSListingConfig, parse_css_listing
from .session import BrowserSession

logger = logging.getLogger("scraper.browser.configured")

_HTML_JS = "() => document.documentElement.outerHTML"


class ConfiguredBrowserStore(StoreScraper):
    """Browser equivalent of ``ConfiguredHTMLStore``.

    The same CSS/card parser is reused after Chromium has rendered the page.
    This handles sites such as Banggood whose product cards are absent from a
    plain HTTP response but present in the browser DOM.
    """

    _storefronts: tuple[HTTPStorefront, ...] = ()
    _configs: dict[str, CSSListingConfig] = {}

    @property
    def storefronts(self) -> list[Storefront]:
        return list(self._storefronts)

    async def scrape(
        self,
        storefront_code: str,
        *,
        max_pages_per_category: int,
        concurrency: int,
        dry_run: bool = False,
    ) -> dict:
        sf = next((s for s in self._storefronts if s.code == storefront_code), None)
        if sf is None:
            raise ValueError(f"{self.code}: unknown storefront {storefront_code!r}")
        if max_pages_per_category < 1:
            return {"categories": 0, "products": 0, "items": 0, "dry_run": dry_run}

        kept_ids: set[str] = set()
        raw_ids: set[str] = set()
        category_count = 0
        fetched_pages = 0

        async with BrowserSession(concurrency=concurrency) as session:
            for name, path in sf.listings:
                url = urljoin(sf.base_url, path)
                seen_ids: set[str] = set()
                seen_urls: set[str] = set()
                category_id = None

                for page_idx in range(max_pages_per_category):
                    if url in seen_urls:
                        break
                    seen_urls.add(url)
                    if urlsplit(url).netloc != urlsplit(sf.base_url).netloc:
                        raise ValueError(f"{sf.code}: listing changed host")
                    if fetched_pages:
                        await asyncio.sleep(1.5)

                    if page_idx == 0:
                        await session.warm(sf.code, url, extract_js=_HTML_JS)
                        final_url = session.page(sf.code).url
                        html = await session.page(sf.code).content()
                    else:
                        final_url, html = await session.goto_and_extract(
                            sf.code, url, _HTML_JS,
                        )
                    if urlsplit(final_url).netloc != urlsplit(sf.base_url).netloc:
                        raise ValueError(f"{sf.code}: unexpected storefront redirect")
                    if not isinstance(html, str):
                        raise ValueError(f"{sf.code}: browser returned no HTML")

                    page = parse_css_listing(html, sf, final_url, self._configs[sf.code])
                    fetched_pages += 1
                    new_ids = page.raw_ids - seen_ids
                    if not new_ids:
                        break
                    if not seen_ids:
                        category_count += 1
                        if not dry_run:
                            category_id = db.upsert_category(
                                storefront=sf.code, name=name, slug=slugify(name),
                                breadcrumb=name, depth=0, parent_id=None,
                            )

                    products = [p for p in page.products if p.product_id in new_ids]
                    for product in products:
                        product.category_id = category_id
                        product.is_outlet |= is_outlet_category(name, path)
                    if not dry_run:
                        db.upsert_products(products)
                    seen_ids.update(page.raw_ids)
                    raw_ids.update(page.raw_ids)
                    kept_ids.update(p.product_id for p in products)
                    logger.info(
                        "%s %s: %d items, %d qualifying deals",
                        sf.code, name, len(page.raw_ids), len(products),
                    )
                    if not page.next_url:
                        break
                    url = urljoin(final_url, page.next_url)

        return {
            "categories": category_count,
            "products": len(kept_ids),
            "items": len(raw_ids),
            "dry_run": dry_run,
        }

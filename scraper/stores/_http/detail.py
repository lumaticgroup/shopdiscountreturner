"""Shared listing-plus-detail flow for stores with prices on product pages."""

import asyncio
import logging
from abc import abstractmethod
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urljoin, urlsplit

import httpx

import db
from scraper.base import Storefront, StoreScraper
from scraper.categories import is_outlet_category, slugify
from scraper.models import ScrapedProduct

from . import HTTPStorefront, _get_listing

logger = logging.getLogger("scraper.http.detail")


@dataclass(frozen=True)
class ListingProductRef:
    product_id: str
    name: str
    url: str
    image_url: Optional[str] = None
    brand: Optional[str] = None


@dataclass
class DetailListingPage:
    products: list[ListingProductRef]
    next_url: Optional[str] = None


class DetailEnrichedHTTPStore(StoreScraper):
    """Fetch listing cards, then enrich them from product-detail pages.

    This is intentionally separate from ``HTTPListingStore``: a listing card
    may expose only a current price while the trustworthy original price is
    available on the detail page.  Detail failures are skipped individually;
    a page is considered blocked only when every attempted detail request
    fails at the transport/parsing level.
    """

    _storefronts: tuple[HTTPStorefront, ...] = ()
    detail_limit = 24
    detail_timeout = 15.0

    @property
    def storefronts(self) -> list[Storefront]:
        return list(self._storefronts)

    @abstractmethod
    def parse_listing(
        self, html: str, sf: HTTPStorefront, url: str,
    ) -> DetailListingPage:
        """Extract product references and the actual next-page link."""

    @abstractmethod
    def parse_detail(
        self, html: str, sf: HTTPStorefront, ref: ListingProductRef,
    ) -> Optional[ScrapedProduct]:
        """Return a qualifying product, or None for a valid non-deal page."""

    def detail_url(self, ref: ListingProductRef) -> str:
        """Return the read endpoint for the product linked by the listing."""
        return ref.url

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
        detail_sem = asyncio.Semaphore(max(1, concurrency))

        async with httpx.AsyncClient(
            timeout=40.0,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept-Language": "tr-TR,tr;q=0.9,en;q=0.8",
            },
        ) as client:
            for name, path in sf.listings:
                url = urljoin(sf.base_url, path)
                seen_ids: set[str] = set()
                seen_urls: set[str] = set()
                category_id = None

                for _ in range(max_pages_per_category):
                    if url in seen_urls:
                        break
                    seen_urls.add(url)
                    if urlsplit(url).netloc != urlsplit(sf.base_url).netloc:
                        raise ValueError(f"{sf.code}: listing changed host")
                    if fetched_pages:
                        await asyncio.sleep(1.5)

                    response = await _get_listing(client, url)
                    if response.url.host != urlsplit(sf.base_url).hostname:
                        raise ValueError(f"{sf.code}: unexpected storefront redirect")
                    page = self.parse_listing(response.text, sf, str(response.url))
                    fetched_pages += 1

                    refs = [ref for ref in page.products if ref.product_id not in seen_ids]
                    if not refs:
                        break
                    if not seen_ids:
                        category_count += 1
                        if not dry_run:
                            category_id = db.upsert_category(
                                storefront=sf.code, name=name, slug=slugify(name),
                                breadcrumb=name, depth=0, parent_id=None,
                            )

                    raw_ids.update(ref.product_id for ref in refs)
                    seen_ids.update(ref.product_id for ref in page.products)
                    products, detail_failures = await self._enrich(
                        client, sf, refs[:self.detail_limit], detail_sem,
                    )
                    for product in products:
                        product.category_id = category_id
                        product.is_outlet |= is_outlet_category(name, path)
                    if not dry_run:
                        db.upsert_products(products)
                    kept_ids.update(p.product_id for p in products)
                    logger.info(
                        "%s %s: %d refs, %d qualifying deals, %d detail failures",
                        sf.code, name, len(refs), len(products), detail_failures,
                    )

                    if not page.next_url:
                        break
                    url = urljoin(str(response.url), page.next_url)

        return {
            "categories": category_count,
            "products": len(kept_ids),
            "items": len(raw_ids),
            "dry_run": dry_run,
        }

    async def _enrich(
        self,
        client: httpx.AsyncClient,
        sf: HTTPStorefront,
        refs: list[ListingProductRef],
        sem: asyncio.Semaphore,
    ) -> tuple[list[ScrapedProduct], int]:
        async def one(ref: ListingProductRef):
            async with sem:
                try:
                    url = self.detail_url(ref)
                    if urlsplit(url).hostname != urlsplit(sf.base_url).hostname:
                        raise ValueError("detail changed host")
                    response = await asyncio.wait_for(client.get(url), timeout=self.detail_timeout)
                    response.raise_for_status()
                    if response.url.host != urlsplit(sf.base_url).hostname:
                        raise ValueError("detail changed host")
                    return self.parse_detail(response.text, sf, ref), False
                except Exception as exc:
                    logger.warning("%s: detail failed for %s: %s", sf.code, ref.url, exc)
                    return None, True

        results = await asyncio.gather(*(one(ref) for ref in refs))
        products = [product for product, failed in results if product is not None]
        failures = sum(1 for _, failed in results if failed)
        if results and failures == len(results):
            raise ValueError(f"{sf.code}: all product detail requests failed")
        return products, failures

"""Shared HTTP listing flow for stores with server-rendered product data."""

import asyncio
import logging
import math
import time
from abc import abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.parse import urljoin, urlsplit

import httpx

import config
import db
from scraper.base import Storefront, StoreScraper
from scraper.categories import is_outlet_category, slugify
from scraper.models import ScrapedProduct

logger = logging.getLogger("scraper.http")


@dataclass(frozen=True)
class HTTPStorefront(Storefront):
    base_url: str
    listings: tuple[tuple[str, str], ...]


@dataclass
class ListingPage:
    products: list[ScrapedProduct]
    raw_ids: set[str]
    next_url: Optional[str] = None
    category_names: dict[str, str] = field(default_factory=dict)
    departments: set[str] = field(default_factory=set)


def absolute_url(value: Optional[str], base_url: str) -> Optional[str]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        url = urljoin(base_url, value.strip())
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return url


def discount_prices(price, original_price) -> Optional[tuple[float, float, int]]:
    """Accept real price reductions only; coupons and badges are not prices."""
    if isinstance(price, bool) or isinstance(original_price, bool):
        return None
    try:
        price, original_price = float(price), float(original_price)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in (price, original_price)):
        return None
    if not 0 < price < original_price:
        return None
    pct = round((original_price - price) / original_price * 100)
    if pct <= 0 or pct < config.MIN_DISCOUNT_PCT:
        return None
    return price, original_price, pct


def retry_delay(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        delay = float(value)
    except ValueError:
        try:
            deadline = parsedate_to_datetime(value)
            delay = (deadline - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0, delay) if math.isfinite(delay) else None


async def _get_listing(client: httpx.AsyncClient, url: str) -> httpx.Response:
    # Only repeat an idempotent GET, never a challenge or a whole catalogue.
    try:
        response = await client.get(url)
    except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError):
        await asyncio.sleep(2)
        response = await client.get(url)
    else:
        if response.status_code in (429, 502, 503, 504):
            delay = retry_delay(response.headers.get("Retry-After"))
            if delay is None:
                delay = 60 if response.status_code in (429, 503) else 2
            if delay <= 60:
                logger.warning("Listing temporarily unavailable (%d); retrying in %.0fs",
                               response.status_code, delay)
                await asyncio.sleep(delay)
                response = await client.get(url)
    response.raise_for_status()
    return response


class HTTPListingStore(StoreScraper):
    """Sequential, bounded pagination using each site's actual next-page link.

    Store parsers reject unexpected pages/currencies instead of treating an
    access-denied page as a successful empty scrape. Completed pages are saved
    immediately, so a later network failure does not discard collected deals.
    """

    # Opt in only for feeds whose complete bounded window replaces older deals.
    snapshot = False
    request_delay = 1.5
    request_headers = {"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"}

    async def prepare(self, client: httpx.AsyncClient, sf: HTTPStorefront) -> None:
        pass

    async def fetch_listing(self, client, url):
        return await _get_listing(client, url)

    @abstractmethod
    def parse_page(self, html: str, sf: HTTPStorefront, url: str) -> ListingPage:
        """Extract products, unfiltered IDs and pagination from a listing."""

    async def scrape(
        self,
        storefront_code: str,
        *,
        max_pages_per_category: int,
        concurrency: int,
        dry_run: bool = False,
    ) -> dict:
        sf = next((s for s in self.storefronts if s.code == storefront_code), None)
        if sf is None:
            raise ValueError(f"{self.code}: unknown storefront {storefront_code!r}")

        kept_ids: set[str] = set()
        pending: dict[str, ScrapedProduct] = {}
        raw_ids: set[str] = set()
        classified: dict[str, tuple[Optional[int], bool]] = {}
        category_labels = set()
        departments: dict[str, Optional[int]] = {}
        fetched_pages = 0
        if max_pages_per_category < 1:
            return {"categories": 0, "products": 0, "items": 0, "dry_run": dry_run}

        async with httpx.AsyncClient(
            timeout=40.0,
            follow_redirects=True,
            headers=self.request_headers,
        ) as client:
            await self.prepare(client, sf)
            for name, path in sf.listings:
                url = urljoin(sf.base_url, path)
                seen_ids: set[str] = set()
                seen_urls: set[str] = set()
                category_id = None
                subcategories: dict[str, int] = {}
                outlet = is_outlet_category(name, path)
                for _ in range(max_pages_per_category):
                    if url in seen_urls:
                        if self.snapshot:
                            raise ValueError(f"{sf.code}: pagination loop")
                        break
                    seen_urls.add(url)
                    if urlsplit(url).netloc != urlsplit(sf.base_url).netloc:
                        raise ValueError(f"{sf.code}: listing changed host")
                    if fetched_pages:
                        await asyncio.sleep(self.request_delay)
                    response = await self.fetch_listing(client, url)
                    if response.url.host != urlsplit(sf.base_url).hostname:
                        raise ValueError(f"{sf.code}: unexpected storefront redirect")
                    page = self.parse_page(response.text, sf, str(response.url))
                    fetched_pages += 1
                    new_ids = page.raw_ids - seen_ids
                    if not new_ids:
                        if self.snapshot and (page.raw_ids or not seen_ids):
                            raise ValueError(f"{sf.code}: empty or repeated listing {name}")
                        break
                    if page.departments:
                        for label in sorted(page.departments - departments.keys()):
                            departments[label] = None if dry_run else db.upsert_category(
                                sf.code, label, slugify(label), label, 0, None,
                            )
                    elif not seen_ids:
                        category_labels.add(name)
                        if not dry_run:
                            category_id = db.upsert_category(
                                storefront=sf.code, name=name, slug=slugify(name),
                                breadcrumb=name, depth=0, parent_id=None,
                            )
                    products = [p for p in page.products if p.product_id in new_ids]
                    for product in products:
                        product.category_id = category_id
                        product.is_outlet |= outlet
                        label = " ".join(page.category_names.get(product.product_id, "").split())
                        if page.departments:
                            product.category_id = departments[label]
                        elif not dry_run and category_id is not None and 0 < len(label) <= 80:
                            if label not in subcategories:
                                subcategories[label] = db.upsert_category(
                                    storefront=sf.code, name=label, slug=slugify(label),
                                    breadcrumb=f"{name} > {label}", depth=1, parent_id=category_id,
                                )
                            product.category_id = subcategories[label]
                        # A store can provide specific listings before a catch-all.
                        # Keep the first category even when refreshing the price from a later listing.
                        first_id, first_outlet = classified.setdefault(
                            product.product_id, (product.category_id, product.is_outlet),
                        )
                        product.category_id = first_id
                        product.is_outlet |= first_outlet
                    if not dry_run:
                        if self.snapshot:
                            pending.update((p.product_id, p) for p in products)
                        else:
                            db.upsert_products(products)
                    seen_ids.update(page.raw_ids)
                    raw_ids.update(page.raw_ids)
                    kept_ids.update(p.product_id for p in products)
                    logger.info("%s %s: %d items, %d qualifying deals", sf.code, name,
                                len(page.raw_ids), len(products))
                    if not page.next_url:
                        break
                    url = urljoin(str(response.url), page.next_url)

        if self.snapshot and not dry_run and raw_ids:
            expiry = int(time.time()) + 86400
            db.upsert_products(list(pending.values()), snapshot_store=sf.code,
                               expirations={pid: expiry for pid in pending})
        return {"categories": len(category_labels) + len(departments), "products": len(kept_ids),
                "items": len(raw_ids), "dry_run": dry_run}

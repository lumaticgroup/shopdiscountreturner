"""LC Waikiki Turkey listing plus product-detail price enrichment."""

import httpx

from .._http.detail import DetailEnrichedHTTPStore
from scraper.base import Storefront
from .api import parse_detail, parse_listing
from .storefronts import STOREFRONTS


class LCWaikikiStore(DetailEnrichedHTTPStore):
    code = "lcwaikiki"
    display_name = "LC Waikiki"
    _storefronts = tuple(STOREFRONTS.values())

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        try:
            return await super().scrape(
                storefront_code, max_pages_per_category=max_pages_per_category,
                concurrency=concurrency, dry_run=dry_run,
            )
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 403 or storefront_code != "lcwaikiki_tr":
                raise
            from .combup import scrape
            return await scrape(dry_run=dry_run)

    def parse_listing(self, html, sf, url):
        return parse_listing(html, sf, url)

    def parse_detail(self, html, sf, ref):
        return parse_detail(html, sf, ref)


store = LCWaikikiStore()

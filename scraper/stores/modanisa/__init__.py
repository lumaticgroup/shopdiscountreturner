"""Modanisa listings with an explicit shipping country per scrape session."""

import httpx

from .._http import HTTPListingStore
from .api import parse_listing
from .storefronts import STOREFRONTS


class ModanisaStore(HTTPListingStore):
    code = "modanisa"
    display_name = "Modanisa"

    @property
    def storefronts(self):
        return list(STOREFRONTS.values())

    async def prepare(self, client, sf):
        response = await client.get(sf.base_url + "/en/")
        response.raise_for_status()
        # Same form used by the site's public Shipping To selector. Cookies
        # stay in this scrape's client and cannot leak between storefronts.
        response = await client.post(
            sf.base_url + "/en/api/change_shipping_country.php",
            data={"shipping_country": sf.country_id},
        )
        response.raise_for_status()

    async def fetch_listing(self, client, url):
        # The outlet can take ~45s to return a 503. Leave time for product pages.
        response = await client.get(url, timeout=18)
        response.raise_for_status()
        return response

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        from .sitemap import collect
        try:
            return await super().scrape(storefront_code, max_pages_per_category=max_pages_per_category,
                                        concurrency=concurrency, dry_run=dry_run)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (502, 503, 504):
                raise
        except httpx.TimeoutException:
            pass
        return await collect(self, STOREFRONTS[storefront_code], dry_run)

    parse_page = staticmethod(parse_listing)


store = ModanisaStore()

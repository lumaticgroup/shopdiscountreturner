"""Hepsiburada Turkey offers rechecked by the public İndirim Uzmanı catalogue."""

from scraper.base import StoreScraper
from .._http import HTTPStorefront
from .._http.indirim import scrape_editor_offers


class HepsiburadaStore(StoreScraper):
    code = "hepsiburada"
    display_name = "Hepsiburada"
    _market = HTTPStorefront(
        code="hepsiburada_tr", display_name="Hepsiburada Turkey", store_code=code,
        currency="TRY", base_url="https://www.hepsiburada.com", listings=(),
    )

    @property
    def storefronts(self):
        return [self._market]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        if storefront_code != self._market.code:
            raise ValueError(f"Unknown Hepsiburada market: {storefront_code}")
        if max_pages_per_category < 1:
            return {"products": 0, "categories": 0, "items": 0, "dry_run": dry_run}
        return await scrape_editor_offers(self._market, dry_run=dry_run)


store = HepsiburadaStore()

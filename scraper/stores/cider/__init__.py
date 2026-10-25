"""Cider sale listings from the public server-rendered collection page."""

from .._http import HTTPListingStore
from scraper.base import Storefront
from .api import parse_listing
from .storefronts import STOREFRONTS


class CiderStore(HTTPListingStore):
    code = "cider"
    display_name = "Cider"

    @property
    def storefronts(self) -> list[Storefront]:
        return list(STOREFRONTS.values())

    def parse_page(self, html, sf, url):
        return parse_listing(html, sf, url)


store = CiderStore()

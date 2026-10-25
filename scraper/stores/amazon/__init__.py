"""Amazon.ae Goldbox deals using the server-rendered deal cards."""

from .._http import HTTPListingStore
from scraper.base import Storefront
from .api import parse_listing
from .storefronts import STOREFRONTS


class AmazonStore(HTTPListingStore):
    code = "amazon"
    display_name = "Amazon"

    @property
    def storefronts(self) -> list[Storefront]:
        return list(STOREFRONTS.values())

    def parse_page(self, html, sf, url):
        return parse_listing(html, sf, url)


store = AmazonStore()

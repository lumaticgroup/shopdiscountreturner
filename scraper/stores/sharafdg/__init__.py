"""Selected Sharaf DG offers with direct UAE product links."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class SharafDGStore(DealOasisStore):
    code = "sharafdg"
    display_name = "Sharaf DG"
    listing_path = "/sharaf-dg-offers"
    _market = Storefront(code="sharafdg_uae", display_name="Sharaf DG UAE",
                         store_code=code, currency="AED")

    def product_id(self, url):
        match = re.fullmatch(r"https://uae\.sharafdg\.com/product/([a-z0-9]+(?:-[a-z0-9]+)*)/?", url)
        return match[1] if match else None


store = SharafDGStore()

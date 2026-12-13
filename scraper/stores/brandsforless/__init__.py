"""Selected Brands For Less UAE offers linked to the original product."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class BrandsForLessStore(DealOasisStore):
    code = "brandsforless"
    display_name = "Brands For Less"
    listing_path = "/brands-for-less-uae-deals"
    _market = Storefront(code="brandsforless_uae", display_name="Brands For Less UAE",
                         store_code=code, currency="AED")

    def product_id(self, url):
        match = re.fullmatch(r"https://www\.brandsforless\.com/en-ae/[a-z0-9-]+/([0-9]+)/p/?", url)
        return match[1] if match else None

    def category(self, title, source_category):
        if source_category == "Fashion":
            for pattern, category in (
                (r"\b(jeans|coats?|raincoats?|briefs|bras?|dress|dresses|shirts?|trousers|jackets?|shorts|skirts?)\b", "Clothing"),
                (r"\b(shoes?|boots?|sneakers?|sandals?|loafers?)\b", "Footwear"),
                (r"\b(watch|watches)\b", "Watches"),
                (r"\b(bags?|belts?|handbags?|wallets?|backpacks?)\b", "Bags & Accessories"),
            ):
                if re.search(pattern, title, re.I):
                    return category
        return source_category


store = BrandsForLessStore()

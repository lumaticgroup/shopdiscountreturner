"""Selected Namshi UAE offers with original variant links."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore

VARIANT = re.compile(r"https://www\.namshi\.com/uae-en/buy-[\w-]+/([A-Z0-9]+)/p/")


class NamshiStore(DealOasisStore):
    code = "namshi"
    display_name = "Namshi"
    listing_path = "/namshi-sale-uae"
    _market = Storefront(code="namshi_uae", display_name="Namshi UAE", store_code=code, currency="AED")

    def product_id(self, url):
        match = VARIANT.fullmatch(url)
        return match[1] if match else None

    def category(self, title, source_category):
        # The publisher sometimes labels a camera bag as electronics.
        for pattern, category in (
            (r"\b(bag|handbag|backpack|wallet|crossbody|tote)\b", "Bags & Accessories"),
            (r"\b(shoes?|sneakers?|sandals?|loafers?|slippers?|boots?|trainers?)\b", "Footwear"),
            (r"\b(hoodie|shirt|tee|polo|top|dress|jeans|trousers|jacket|sweatshirt)\b", "Clothing"),
        ):
            if re.search(pattern, title, re.I):
                return category
        return source_category


store = NamshiStore()

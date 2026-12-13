"""Selected Farfetch UAE offers from DealOasis."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class FarfetchStore(DealOasisStore):
    code = "farfetch"
    display_name = "Farfetch"
    listing_path = "/farfetch-promo-code-uae"
    _market = Storefront(code="farfetch_uae", display_name="Farfetch UAE", store_code=code, currency="AED")

    def product_id(self, url):
        match = re.fullmatch(
            r"https://www\.farfetch\.com/ae/shopping/(?:women|men|kids)/[a-z0-9-]+-item-([0-9]+)\.aspx", url
        )
        return match[1] if match else None

    def category(self, title, source_category):
        if source_category == "Fashion":
            for pattern, category in (
                (r"\b(sneakers?|boots?|shoes?|sandals?|loafers?|pumps)\b", "Footwear"),
                (r"\b(bag|handbag|tote|backpack|clutch|wallet|cap|belt|helmet|sunglasses)\b", "Accessories"),
                (r"\b(dress|skirt|jeans|jacket|coat|shirt|sweater|trousers|hoodie)\b", "Clothing"),
            ):
                if re.search(pattern, title, re.I):
                    return category
        return source_category


store = FarfetchStore()

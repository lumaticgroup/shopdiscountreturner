"""Selected Centrepoint UAE offers with the original product or colour-variant SKU."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class CentrepointStore(DealOasisStore):
    code = "centrepoint"
    display_name = "Centrepoint"
    listing_path = "/centrepoint-sale-uae"
    _market = Storefront(code="centrepoint_uae", display_name="Centrepoint UAE", store_code=code, currency="AED")

    def product_id(self, url):
        match = re.fullmatch(
            r"https://www\.centrepointstores\.com/ae/en/buy-[a-z0-9-]+/p/([A-Za-z0-9][A-Za-z0-9-]*)/?", url
        )
        return match[1] if match else None

    def category(self, title, source_category):
        if source_category == "Fashion":
            for pattern, name in (
                (r"\b(watch|watches)\b", "Watches"),
                (r"\b(shoes?|sneakers?|sandals?|boots?|loafers?)\b", "Footwear"),
                (r"\b(trousers|shorts|joggers|pants|jackets?|cardigans?|dresses|shirts?)\b", "Clothing"),
            ):
                if re.search(pattern, title, re.I):
                    return name
        return source_category


store = CentrepointStore()

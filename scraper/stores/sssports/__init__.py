"""Selected Sun & Sand Sports UAE offers with colour-specific product links."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class SunAndSandSportsStore(DealOasisStore):
    code = "sssports"
    display_name = "Sun & Sand Sports"
    listing_path = "/sun-and-sand-sports-sale-uae"
    _market = Storefront(code="sssports_uae", display_name="Sun & Sand Sports UAE",
                         store_code=code, currency="AED")

    def product_id(self, url):
        match = re.fullmatch(r"https://en-ae\.sssports\.com/[a-z0-9-]+/([A-Z0-9]+(?:-[A-Z0-9]+)*)\.html", url)
        return match[1] if match else None

    def category(self, title, source_category):
        if source_category == "Fashion":
            for pattern, category in (
                (r"\b(shoes?|boots?|trainers?|sneakers?|sandals?|slides?)\b", "Footwear"),
                (r"\b(shirts?|sweatshirts?|hoodies?|shorts|leggings|pants|jackets?|tops?)\b", "Clothing"),
                (r"\b(caps?|bags?|backpacks?|hats?)\b", "Accessories"),
            ):
                if re.search(pattern, title, re.I):
                    return category
        return source_category


store = SunAndSandSportsStore()

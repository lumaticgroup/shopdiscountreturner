"""Selected Carrefour UAE offers with the retailer's numeric product ID."""

import re

from scraper.base import Storefront
from .._http.dealoasis import DealOasisStore


class CarrefourStore(DealOasisStore):
    code = "carrefour"
    display_name = "Carrefour"
    listing_path = "/carrefour-offers-uae"
    _market = Storefront(code="carrefour_uae", display_name="Carrefour UAE",
                         store_code=code, currency="AED")

    def product_id(self, url):
        match = re.fullmatch(
            r"https://www\.carrefouruae\.com/mafuae/en/(?:[a-z0-9-]+/)+p/([0-9]+)/?", url
        )
        return match[1] if match else None

    def category(self, title, source_category):
        for pattern, category in (
            (r"\b(parfum|perfume|edp|edt)\b", "Fragrances"),
            (r"\b(supplements?|softgels?|creatine|ubiquinol|vitamins?)\b", "Supplements"),
            (r"\b(face wash|cleanser|moisturizer)\b", "Skin Care"),
        ):
            if re.search(pattern, title, re.I):
                return category
        return source_category


store = CarrefourStore()

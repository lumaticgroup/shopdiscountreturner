"""SQUATWOLF UAE public sale data for available sizes."""

import json
import re

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices
from .._http.flight import flight_text


_PRODUCTS_START = '{"products":[{"id":"gid://shopify/Product/'
_HANDLE = re.compile(r"[a-z0-9][a-z0-9-]*")


class SquatwolfStore(HTTPListingStore):
    code = "squatwolf"
    display_name = "SQUATWOLF"
    _storefronts = (HTTPStorefront(
        code="squatwolf_uae", display_name="SQUATWOLF UAE", currency="AED", store_code=code,
        base_url="https://squatwolf.com", listings=(("Sale", "/en-ae/collections/sale"),),
    ),)

    @property
    def storefronts(self):
        return list(self._storefronts)

    def parse_page(self, html, sf, url):
        data = flight_text(BeautifulSoup(html, "lxml"))
        start = data.find(_PRODUCTS_START)
        if start < 0:
            raise ValueError(f"{sf.code}: sale page did not contain a product list")
        listing, _ = json.JSONDecoder().raw_decode(data, start)
        products, raw_ids = [], set()
        for item in listing["products"]:
            product_id = str(item.get("id", "")).removeprefix("gid://shopify/Product/")
            if not product_id.isdecimal():
                continue
            raw_ids.add(product_id)
            handle, name = item.get("handle"), item.get("title")
            if not item.get("availableForSale") or not name or not isinstance(handle, str) or not _HANDLE.fullmatch(handle):
                continue
            comparison = item.get("compareAtPriceRange") or {}
            previous = comparison.get("minVariantPrice") or {}
            # A shared reference price can be applied across sizes when the
            # source reports the same minimum and maximum comparison price.
            if previous != comparison.get("maxVariantPrice") or previous.get("currencyCode") != sf.currency:
                continue
            choices = []
            for variant in item.get("variants") or []:
                price = variant.get("price") or {}
                variant_id = str(variant.get("id", "")).removeprefix("gid://shopify/ProductVariant/")
                if not variant.get("availableForSale") or price.get("currencyCode") != sf.currency or not variant_id.isdecimal():
                    continue
                discount = discount_prices(price.get("amount"), previous.get("amount"))
                if discount:
                    choices.append((variant_id, discount))
            if not choices:
                continue
            variant_id, (sale, original, percent) = min(choices, key=lambda choice: choice[1][0])
            products.append(ScrapedProduct(
                product_id=product_id, storefront=sf.code, name=name[:200], brand="SQUATWOLF",
                url=f"{sf.base_url}/en-ae/products/{handle}?variant={variant_id}",
                price=sale, original_price=original, discount_pct=percent, currency=sf.currency,
                image_url=absolute_url((item.get("featuredImage") or {}).get("url"), sf.base_url),
            ))
        return ListingPage(products, raw_ids)


store = SquatwolfStore()

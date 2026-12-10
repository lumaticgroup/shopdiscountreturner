"""Mumzworld UAE collection data published in its storefront HTML."""

import json
import re

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices
from .._http.flight import flight_text


_COLLECTION = "/en/c/collections/clearance-sale"
_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]*")


class MumzworldStore(HTTPListingStore):
    code = "mumzworld"
    display_name = "Mumzworld"
    _storefronts = (HTTPStorefront(
        code="mumzworld_uae", display_name="Mumzworld UAE", currency="AED", store_code=code,
        base_url="https://www.mumzworld.com",
        listings=(
            ("Clearance · Toys", f"{_COLLECTION}?category_id%5Bfilter%5D=Toys%2C918"),
            ("Clearance · Baby Gear", f"{_COLLECTION}?category_id%5Bfilter%5D=Gear%2C367"),
            ("Clearance", _COLLECTION),
        ),
    ),)

    @property
    def storefronts(self):
        return list(self._storefronts)

    def parse_page(self, html, sf, url):
        items = _collection_items(html)
        if items is None:
            raise ValueError(f"{sf.code}: missing UAE collection data")
        products, raw_ids = [], set()
        for item in items:
            if not isinstance(item.get("id"), int):
                continue
            product_id = str(item["id"])
            raw_ids.add(product_id)
            if item.get("type_id") != "simple" or item.get("stock_status") != "IN_STOCK":
                continue
            minimum = (item.get("price_range") or {}).get("minimum_price") or {}
            now, before = minimum.get("final_price") or {}, minimum.get("regular_price") or {}
            if now.get("currency") != sf.currency or before.get("currency") != sf.currency:
                continue
            prices = discount_prices(now.get("value"), before.get("value"))
            name, slug = item.get("name"), item.get("url_key")
            if not prices or not name or not isinstance(slug, str) or not _SLUG.fullmatch(slug):
                continue
            sale, original, percent = prices
            products.append(ScrapedProduct(
                product_id=product_id, storefront=sf.code, name=name[:200], brand=item.get("brand"),
                url=f"{sf.base_url}/en/{slug}", price=sale, original_price=original, discount_pct=percent,
                currency=sf.currency,
                image_url=absolute_url((item.get("small_image") or {}).get("url"), sf.base_url),
            ))
        return ListingPage(products, raw_ids)


def _collection_items(html):
    soup = BeautifulSoup(html, "lxml")
    for line in flight_text(soup).splitlines():
        if '"categoryProducts"' not in line or '"page_info"' not in line:
            continue
        row = json.loads(line.partition(":")[2])
        if not isinstance(row, list) or len(row) != 4 or not isinstance(row[3], dict):
            continue
        queries = row[3].get("state", {}).get("queries", [])
        for query in queries:
            key = query.get("queryKey", [])
            if len(key) != 2 or key[0] != "categoryProducts" or key[1].get("countryCode") != "AE":
                continue
            pages = query["state"]["data"]["pages"]
            return [item for page in pages for item in page["products"]["items"]]
    return None


store = MumzworldStore()

"""Toy Corner UAE products from its public WooCommerce Store API."""

from html import unescape
import json
from urllib.parse import parse_qs, urlencode, urlsplit

from scraper.models import ScrapedProduct

from .._http import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices


_PAGE_SIZE = 50


class ToyCornerStore(HTTPListingStore):
    code = "toycorner"
    display_name = "Toy Corner"
    _storefronts = (HTTPStorefront(
        code="toycorner_uae", display_name="Toy Corner UAE", currency="AED", store_code=code,
        base_url="https://toycorner.ae",
        listings=(("Sale", f"/wp-json/wc/store/v1/products?on_sale=true&per_page={_PAGE_SIZE}"),),
    ),)

    @property
    def storefronts(self):
        return list(self._storefronts)

    def parse_page(self, html, sf, url):
        items = json.loads(html)
        if not isinstance(items, list):
            raise ValueError(f"{sf.code}: expected a catalog page")
        if items and not any((item.get("prices") or {}).get("currency_code") == sf.currency for item in items):
            raise ValueError(f"{sf.code}: unexpected catalog currency")

        products, raw_ids = [], set()
        category_names = {}
        for item in items:
            if not isinstance(item.get("id"), int):
                continue
            product_id = str(item["id"])
            raw_ids.add(product_id)
            if (item.get("type") != "simple" or item.get("is_in_stock") is not True
                    or item.get("on_sale") is not True or item.get("is_purchasable") is not True):
                continue
            amounts = item.get("prices") or {}
            if amounts.get("currency_code") != sf.currency or amounts.get("currency_minor_unit") != 2:
                continue
            current, original = amounts.get("price"), amounts.get("regular_price")
            if current != amounts.get("sale_price") or not all(
                isinstance(amount, str) and amount.isascii() and amount.isdecimal()
                for amount in (current, original)
            ):
                continue
            prices = discount_prices(int(current) / 100, int(original) / 100)
            product_url = absolute_url(item.get("permalink"), sf.base_url)
            name = item.get("name")
            if not prices or not name or not product_url or urlsplit(product_url).hostname != urlsplit(sf.base_url).hostname:
                continue
            sale, was, pct = prices
            image = next(iter(item.get("images") or []), {})
            products.append(ScrapedProduct(
                product_id=product_id, storefront=sf.code, name=unescape(name)[:200], url=product_url,
                image_url=absolute_url(image.get("src"), sf.base_url), price=sale, original_price=was,
                discount_pct=pct, currency=sf.currency,
            ))
            categories = item.get("categories")
            if isinstance(categories, list) and len(categories) == 1 and isinstance(categories[0], dict):
                category = categories[0].get("name")
                if isinstance(category, str):
                    category_names[product_id] = unescape(category)
        next_url = None
        if len(items) == _PAGE_SIZE:
            location = urlsplit(url)
            query = parse_qs(location.query)
            query["page"] = [str(int(query.get("page", ["1"])[0]) + 1)]
            next_url = location._replace(query=urlencode(query, doseq=True)).geturl()
        return ListingPage(products, raw_ids, next_url, category_names)


store = ToyCornerStore()

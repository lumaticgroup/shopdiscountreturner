"""ACE UAE sale listings with SKU-level availability checks."""

import asyncio
import json
import re
import time

import httpx
from bs4 import BeautifulSoup

import db
from scraper.base import StoreScraper
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, absolute_url, discount_prices

BASE = "https://www.aceuae.com"
# The server renders the same products for ?page=2 and ?page=3.
# Use separate public sale collections and deduplicate by SKU.
COLLECTIONS = ("shop-all-offers", "deals-under-49", "deals-under-99", "deals-under-149", "deals-under-199")
MARKER = 'window[Symbol.for("InstantSearchInitialResults")]'


def parse_listing(html):
    soup = BeautifulSoup(html, "lxml")
    script = next((n.get_text() for n in soup.select("script") if MARKER in n.get_text()), "")
    if not script:
        raise ValueError("ACE sale listing missing")
    data, _ = json.JSONDecoder().raw_decode(script.split(MARKER, 1)[1].partition("=")[2].lstrip())
    hits = data["ace_prod_product_ae"]["results"][0]["hits"]
    links = {}
    for link in soup.select('a[href^="/en/products/"]'):
        match = re.fullmatch(r"/en/products/[^/?#]+/([0-9]+)", link["href"])
        if match:
            links[match[1]] = BASE + link["href"]
    items = {}
    for row in hits:
        pid = str(row["productID"])
        if pid not in links:
            continue
        category = row.get("c_category_lvl1", {}).get("EN") or "Other"
        prices = discount_prices(row.get("productSalePrice"), row.get("productPrice"))
        product = None
        if prices and not row.get("priceRange"):
            sale, original, pct = prices
            product = ScrapedProduct(product_id=pid, storefront="ace_uae", name=row["ProductTitle"]["EN"],
                                     url=links[pid], price=sale, original_price=original,
                                     discount_pct=pct, currency="AED", brand=row.get("brand", {}).get("EN"))
        items[pid] = category, product
    if not items:
        raise ValueError("ACE product links do not match the listing")
    return items


def in_stock(html, product):
    soup = BeautifulSoup(html, "lxml")
    for node in soup.select('script[type="application/ld+json"]'):
        data = json.loads(node.get_text())
        if not isinstance(data, dict) or data.get("@type") != "Product":
            continue
        if str(data.get("sku")) != product.product_id:
            continue
        offer = data.get("offers") or {}
        if (not isinstance(offer, dict) or offer.get("priceCurrency") != "AED"
                or offer.get("availability") != "https://schema.org/InStock"
                or discount_prices(offer.get("price"), product.original_price) !=
                (product.price, product.original_price, product.discount_pct)):
            return False
        original = soup.select_one('span[class*="ProductTitlePrice_productSalePrice"]')
        if not original:
            return False
        amount = re.fullmatch(r"AED\s+([0-9,.]+)", original.get_text(strip=True))
        if not amount or float(amount[1].replace(",", "")) != product.original_price:
            return False
        product.image_url = absolute_url(data.get("image"), BASE)
        return True
    raise ValueError("Missing matching ACE product")


class AceStore(StoreScraper):
    code = "ace"
    display_name = "ACE"
    storefronts = [HTTPStorefront(code="ace_uae", display_name="ACE UAE", currency="AED",
                                  store_code=code, base_url=BASE, listings=tuple((name, "/en/category/offers/" + name) for name in COLLECTIONS))]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        if storefront_code != "ace_uae":
            raise ValueError("Unknown ACE market")
        items = {}
        limit = asyncio.Semaphore(max(1, min(3, concurrency)))
        async with httpx.AsyncClient(timeout=20) as client:
            for _, path in self.storefronts[0].listings[:max(0, max_pages_per_category)]:
                response = await client.get(BASE + path)
                response.raise_for_status()
                items.update(parse_listing(response.text))

            async def verify(product):
                async with limit:
                    response = await client.get(product.url)
                if response.status_code in (404, 410):
                    return None
                response.raise_for_status()
                return product if in_stock(response.text, product) else None

            results = await asyncio.gather(*(verify(p) for _, p in items.values() if p))
        products = [p for p in results if p]
        categories = {category for category, _ in items.values()}
        if items and not dry_run:
            ids = {name: db.upsert_category(storefront_code, name, slugify(name), name, 0, None)
                   for name in categories}
            for product in products:
                product.category_id = ids[items[product.product_id][0]]
            expiry = int(time.time()) + 86400
            db.upsert_products(products, snapshot_store=storefront_code,
                               expirations={p.product_id: expiry for p in products})
        return {"items": len(items), "products": len(products), "categories": len(categories),
                "dry_run": dry_run, "source": "ACE UAE"}


store = AceStore()

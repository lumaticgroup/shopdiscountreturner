"""Gap UAE sale prices and stock for each listed colour."""

import json
import time
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

import db
from scraper.base import StoreScraper
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, _get_listing, absolute_url, discount_prices

BASE = "https://www.gap.ae"
PAGE_SIZE = 120


def parse_page(html):
    soup = BeautifulSoup(html, "lxml")
    cards = soup.select(".js-product-tile[data-pid]")
    items = {}
    for card in cards:
        pid = card["data-pid"]
        data = json.loads(card["data-gtm-enhancedecommerce-impression"])[0]
        anchor = card.select_one('a[itemprop="url"][href]')
        url = absolute_url(anchor["href"], BASE) if anchor else None
        if not url or not url.startswith(BASE + "/en/") or not urlsplit(url).path.endswith("/" + pid + ".html"):
            continue
        if (data.get("item_id") != pid or data.get("item_variant") != pid
                or data.get("currency") != "AED" or not data.get("item_name")):
            continue
        category = (data.get("item_category") or "Other").replace("-", " ").title()
        if category in ("Sale", "Hidden Categories"):
            category = "Other"
        elif category == "Baby And Toddler":
            category = "Baby & Toddler"
        items[pid] = category, None
        if data.get("item_in_stock") is not True:
            continue
        if {n.get("content") for n in card.select('[itemprop="priceCurrency"]')} != {"AED"}:
            continue
        current = card.select_one('.current-price [itemprop="price"][content]')
        original = card.select_one('.old-price [itemprop="price"][content]')
        if not current or not original:
            continue
        prices = discount_prices(current["content"], original["content"])
        if not prices:
            continue
        sale, was, pct = prices
        if was != data.get("price") or round(was - sale, 2) != data.get("discount"):
            continue
        image = card.select_one('img[itemprop="image"]')
        src = image.get("srcset", "").split() if image else []
        items[pid] = category, ScrapedProduct(
            product_id=pid, storefront="gap_uae", name=data["item_name"], brand="Gap",
            url=url, image_url=absolute_url(src[0], BASE) if src else None,
            price=sale, original_price=was, discount_pct=pct, currency="AED",
        )
    if not items:
        raise ValueError("Missing Gap UAE sale cards")
    return items, bool(soup.select_one("button.js-show-more[data-url]"))


class GapStore(StoreScraper):
    code = "gap"
    display_name = "Gap"
    storefronts = [HTTPStorefront(code="gap_uae", display_name="Gap UAE", currency="AED",
                                  store_code=code, base_url=BASE, listings=(("Sale", "/en/sale"),))]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        if storefront_code != "gap_uae":
            raise ValueError("Unknown Gap market")
        items = {}
        async with httpx.AsyncClient(timeout=30) as client:
            # The public sale page accepts offsets even when the grid widget fails.
            for page in range(max_pages_per_category):
                url = f"{BASE}/en/sale?start={page * PAGE_SIZE}&sz={PAGE_SIZE}"
                response = await _get_listing(client, url)
                batch, more = parse_page(response.text)
                if not batch.keys() - items.keys():
                    raise ValueError("Repeated Gap sale page")
                items.update(batch)
                if not more:
                    break
        categories = {category for category, _ in items.values()}
        products = [p for _, p in items.values() if p]
        if items and not dry_run:
            ids = {name: db.upsert_category(storefront_code, name, slugify(name), name, 0, None)
                   for name in categories}
            for product in products:
                product.category_id = ids[items[product.product_id][0]]
            expiry = int(time.time()) + 86400
            db.upsert_products(products, snapshot_store=storefront_code,
                               expirations={p.product_id: expiry for p in products})
        return {"items": len(items), "products": len(products), "categories": len(categories),
                "dry_run": dry_run, "source": "Gap UAE"}


store = GapStore()

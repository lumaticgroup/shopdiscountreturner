"""LightInTheBox international USD offers confirmed on individual product pages."""

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

import db
from scraper.base import StoreScraper
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, discount_prices
from .._http.jsonld import structured_objects

BASE = "https://www.lightinthebox.com"
PRODUCT = re.compile(r"https://www\.lightinthebox\.com/en/p/[^/?#]+_p([0-9]+)\.html")
logger = logging.getLogger(__name__)


def amount(node):
    if node:
        match = re.fullmatch(r"\$([0-9]+(?:,[0-9]{3})*(?:\.[0-9]{1,2})?)", node.get_text(strip=True))
        if match:
            return match[1].replace(",", "")
    return None


def listing(html):
    items = {}
    for card in BeautifulSoup(html, "lxml").select("a.prod-item-wrapper[data-id][href]"):
        url = card["href"].partition("?")[0]
        match = PRODUCT.fullmatch(url)
        name = card.select_one(".prod-name")
        if not match or match[1] != card["data-id"] or not name or not name.get_text(strip=True):
            continue
        price = amount(card.select_one(".price"))
        if not price:
            continue
        prices = discount_prices(price, amount(card.select_one(".list-price")))
        items[match[1]] = None
        if prices:
            sale, original, pct = prices
            items[match[1]] = ScrapedProduct(
                product_id=match[1], storefront="lightinthebox_global", url=url,
                name=name.get_text(" ", strip=True)[:200], price=sale, original_price=original,
                discount_pct=pct, currency="USD",
            )
    if not items:
        raise ValueError("Missing LightInTheBox USD cards")
    return items


def verify(html, product, now):
    soup = BeautifulSoup(html, "lxml")
    data = next((row for row in structured_objects(soup, "Product")
                 if str(row.get("sku")) == product.product_id), None)
    if not data:
        raise ValueError("Missing LightInTheBox SKU")
    offer = data.get("offers")
    if (not isinstance(offer, dict) or offer.get("@type") != "Offer"
            or offer.get("priceCurrency") != "USD" or offer.get("url") != product.url
            or offer.get("availability") != "https://schema.org/InStock"):
        return None
    original = amount(soup.find("del", id="delPrice_" + product.product_id))
    if discount_prices(offer.get("price"), original) != (product.price, product.original_price, product.discount_pct):
        return None
    deadline = now + timedelta(hours=24)
    if offer.get("priceValidUntil"):
        end = datetime.strptime(offer["priceValidUntil"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        deadline = min(deadline, end + timedelta(days=1))
    if deadline <= now:
        return None
    images = data.get("image")
    if isinstance(images, list) and images and isinstance(images[0], dict):
        product.image_url = images[0].get("contentUrl")
    return int(deadline.timestamp())


class LightInTheBoxStore(StoreScraper):
    code = "lightinthebox"
    display_name = "LightInTheBox"
    storefronts = [HTTPStorefront(
        code="lightinthebox_global", display_name="LightInTheBox Global", currency="USD",
        store_code=code, base_url=BASE, listings=(
            ("Women's Clothing", "/c/women-s-clothing_71"),
            ("Men's Clothing", "/c/men-s-clothing_5585"),
            ("Shoes & Accessories", "/c/shoes_3349"),
            ("Home & Garden", "/c/home-and-garden_75"),
        ),
    )]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        sf = self.storefronts[0]
        if storefront_code != sf.code:
            raise ValueError("Unknown LightInTheBox storefront")
        if max_pages_per_category < 1:
            return {"items": 0, "products": 0, "categories": 0, "dry_run": dry_run}
        seen, candidates = set(), {}
        limit = asyncio.Semaphore(max(1, min(concurrency, 3)))
        async with httpx.AsyncClient(timeout=20) as client:
            for category, path in sf.listings:
                response = await client.get(BASE + path)
                response.raise_for_status()
                items = listing(response.text)
                seen.update(items)
                ranked = sorted((p for p in items.values() if p), key=lambda p: -p.discount_pct)
                for product in ranked[:6]:
                    candidates.setdefault(product.product_id, (product, category))

            async def check(product):
                async with limit:
                    response = await client.get(product.url)
                if response.status_code in (404, 410):
                    return None
                response.raise_for_status()
                return verify(response.text, product, datetime.now(timezone.utc))

            results = await asyncio.gather(*(check(p) for p, _ in candidates.values()), return_exceptions=True)
        expirations = {}
        failed = []
        for pid, result in zip(candidates, results):
            if isinstance(result, Exception):
                failed.append((sf.code, pid))
                logger.warning("LightInTheBox detail %s failed: %s", pid, type(result).__name__)
            elif result:
                expirations[pid] = result
        if candidates and len(failed) == len(candidates):
            raise ValueError("LightInTheBox details incomplete")
        products = [candidates[pid][0] for pid in expirations]
        if not dry_run:
            ids = {name: db.upsert_category(sf.code, name, slugify(name), name, 0, None)
                   for name, _ in sf.listings}
            for product in products:
                product.category_id = ids[candidates[product.product_id][1]]
            preserve = []
            for row in db.get_products_by_ids(failed):
                candidate, _ = candidates[row["product_id"]]
                if (row["price"], row["original_price"]) == (candidate.price, candidate.original_price):
                    preserve.append(candidate.product_id)
            db.upsert_products(products, snapshot_store=sf.code, expirations=expirations,
                               preserve_ids=tuple(preserve))
        return {"items": len(seen), "products": len(products), "categories": len(sf.listings),
                "dry_run": dry_run, "source": self.display_name}


store = LightInTheBoxStore()

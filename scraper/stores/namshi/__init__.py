"""Selected UAE offers published on DealOasis, with Namshi variant purchase links."""

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

import db
from scraper.base import Storefront, StoreScraper
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import discount_prices

SOURCE = "https://dealoasis.me"
LISTING = SOURCE + "/namshi-sale-uae"
UAE = timezone(timedelta(hours=4))
VARIANT = re.compile(r"https://www\.namshi\.com/uae-en/buy-[\w-]+/([A-Z0-9]+)/p/")
CONDITIONAL = re.compile(r"\b(coupon|promo code|use code|with code|cashback|app.only|members?.only|minimum spend)\b", re.I)


def _text(card, selector):
    node = card.select_one(selector)
    return node.get_text(" ", strip=True) if node else ""


def _amount(label):
    match = re.fullmatch(r"AED\s+(\d+(?:,\d{3})*(?:\.\d{1,2})?)", label)
    return match[1].replace(",", "") if match else None


def _category(title, source_category):
    # The publisher sometimes labels a camera bag as electronics.
    for pattern, category in (
        (r"\b(bag|handbag|backpack|wallet|crossbody|tote)\b", "Bags & Accessories"),
        (r"\b(shoes?|sneakers?|sandals?|loafers?|slippers?|boots?|trainers?)\b", "Footwear"),
        (r"\b(hoodie|shirt|tee|polo|top|dress|jeans|trousers|jacket|sweatshirt)\b", "Clothing"),
    ):
        if re.search(pattern, title, re.I):
            return category
    return source_category


def _listing(html):
    cards = BeautifulSoup(html, "lxml").select("article.v3Card")
    categories, candidates = set(), {}
    items = 0
    for card in cards:
        merchant, _, category = _text(card, ".v3CardCategory").partition(" • ")
        if merchant != "Namshi" or not category:
            continue
        items += 1
        name = _text(card, ".v3CardTitle")
        category = _category(name, category)
        categories.add(category)
        link = card.select_one("a.cta[href][data-deal-id]")
        detail = card.select_one("a.v3CardTitle[href]")
        if not (name and link and detail):
            continue
        variant = VARIANT.fullmatch(link["href"])
        path = detail["href"]
        if (not variant or not re.fullmatch(r"/deal/[a-f0-9-]{36}", path)
                or path != "/deal/" + link["data-deal-id"]):
            continue
        prices = discount_prices(_amount(_text(card, ".v3CardPrice")), _amount(_text(card, ".v3CardOrigPrice")))
        if (not prices or CONDITIONAL.search(name + " " + _text(card, ".v3CardDesc"))
                or "expired" in _text(card, ".v3CardBadge").lower()):
            continue
        sale, original, pct = prices
        product = ScrapedProduct(product_id=variant[1], storefront="namshi_uae", name=name,
                                 url=link["href"], price=sale, original_price=original,
                                 discount_pct=pct, currency="AED")
        candidates[path] = product, category
    if not items:
        raise ValueError("Unrecognized or empty Namshi offer listing")
    return items, categories, candidates


def _confirmed(html, path, product, now):
    soup = BeautifulSoup(html, "lxml")
    records = (json.loads(script.get_text()) for script in soup.select('script[type="application/ld+json"]'))
    record = next((row for row in records if isinstance(row, dict) and row.get("@type") == "Product"), None)
    if not record:
        raise ValueError("Missing product data on deal detail")
    offer = record.get("offers") or {}
    if (record.get("url") != SOURCE + path or record.get("name") != product.name
            or offer.get("url") != product.url or offer.get("priceCurrency") != "AED"
            or offer.get("availability") != "https://schema.org/InStock"
            or offer.get("offerCount") != 1 or offer.get("lowPrice") != offer.get("highPrice")):
        return None
    prices = discount_prices(offer.get("lowPrice"), product.original_price)
    if not prices or prices[0] != product.price:
        return None
    originals = [_amount(node.get_text(strip=True)) for node in soup.select('[style*="line-through"]')]
    if not any(amount and float(amount) == product.original_price for amount in originals):
        return None
    clock = next((node for node in soup.select("span.material-symbols-outlined")
                  if node.get_text(strip=True) == "schedule"), None)
    if clock is None:
        raise ValueError("Missing publication date on deal detail")
    # Only a calendar date is public. Never extend the offer by fetching it again.
    published = datetime.strptime(str(clock.next_sibling).strip(), "%d %B %Y").replace(tzinfo=UAE)
    deadline = published + timedelta(days=2)
    if published <= now < deadline:
        product.image_url = record.get("image")
        return int(deadline.timestamp())
    return None


class NamshiStore(StoreScraper):
    code = "namshi"
    display_name = "Namshi"
    _market = Storefront(code="namshi_uae", display_name="Namshi UAE", store_code=code, currency="AED")

    @property
    def storefronts(self):
        return [self._market]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        if storefront_code != self._market.code:
            raise ValueError(f"Unknown Namshi storefront {storefront_code!r}")
        if max_pages_per_category < 1:
            return {"categories": 0, "items": 0, "products": 0, "dry_run": dry_run}
        async with httpx.AsyncClient(timeout=20) as client:
            listing = await client.get(LISTING)
            listing.raise_for_status()
            items, categories, candidates = _listing(listing.text)
            limit = asyncio.Semaphore(max(1, min(concurrency, 3)))

            async def verify(path, product, category):
                async with limit:
                    response = await client.get(SOURCE + path)
                if response.status_code in (404, 410):
                    return None
                response.raise_for_status()
                expiry = _confirmed(response.text, path, product, datetime.now(UAE))
                if expiry:
                    return product, category, expiry
                return None

            results = await asyncio.gather(*(verify(path, *item) for path, item in candidates.items()))
        offers = {p.product_id: (p, category, expiry) for p, category, expiry in filter(None, results)}
        if not dry_run:
            ids = {name: db.upsert_category(storefront_code, name, slugify(name), name, 0, None)
                   for name in categories}
            for product, category, _ in offers.values():
                product.category_id = ids[category]
            db.upsert_products([p for p, _, _ in offers.values()], snapshot_store=storefront_code,
                               expirations={pid: item[2] for pid, item in offers.items()})
        return {"items": items, "categories": len(categories), "products": len(offers),
                "source": "DealOasis", "dry_run": dry_run}


store = NamshiStore()

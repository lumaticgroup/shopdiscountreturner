"""Small daily samples for stores without a reliable full listing."""
import os
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx

import db
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from . import discount_prices
from .apify import daily_rows

# With Notino ($0.13), the requested caps total $0.146/day.
SOURCES = {
    "trendyol_uae": ("mina_safwat~trendyol-scraper", "0.008", 10, {
        "searchQueries": ["dress"], "country": "AE", "maxProducts": 10,
        "includeDetails": False, "includeReviews": False}),
    "banggood_global": ("scrapesage~banggood-scraper", "0.008", 4, {
        "searchTerms": ["earbuds"], "currency": "USD", "shipToCountry": "US", "maxProducts": 4,
        "includeProductDetails": False, "includeReviews": False}),
}


def enabled(code):
    return code in SOURCES and bool(os.getenv("NOTINO_APIFY_TOKEN"))


def parse(row, sf):
    if not isinstance(row, dict):
        return None
    name, link = row.get("name"), row.get("url")
    pid = str(row.get("id", ""))
    price, old = row.get("price"), row.get("originalPrice")
    image = row.get("imageUrl")
    if row.get("inStock") is not True or row.get("currency") != sf.currency:
        return None
    if sf.code == "trendyol_uae":
        if row.get("country") != "AE":
            return None
        hosts = ("www.trendyol.ae",)
    elif sf.code == "banggood_global":
        if row.get("shipToCountry") != "US" or not str(row.get("stock")).isdecimal() or int(row["stock"]) < 1:
            return None
        pid, name, image = str(row.get("productId", "")), row.get("title"), row.get("image")
        hosts = ("www.banggood.com",)
    else:
        return None
    if not (isinstance(name, str) and name.strip() and isinstance(link, str) and pid.isascii() and pid.isdecimal()):
        return None
    url = urlsplit(link)
    if url.scheme != "https" or url.netloc not in hosts or not re.search(rf"-p-{pid}(?:\.html)?$", url.path):
        return None
    prices = discount_prices(price, old)
    if not prices or type(row.get("discountPercent")) not in (int, float) or abs(prices[2] - row["discountPercent"]) > 1:
        return None
    label = row.get("category")
    category = label.strip()[:80] if isinstance(label, str) and label.strip() else "Featured"
    return category, ScrapedProduct(
        product_id=pid, storefront=sf.code, name=name.strip()[:200], url=link,
        image_url=image if isinstance(image, str) and image.startswith("https://") else None,
        price=prices[0], original_price=prices[1], discount_pct=prices[2], currency=sf.currency)


async def collect(sf, *, dry_run):
    actor, cap, limit, payload = SOURCES[sf.code]
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    key = "daily:" + sf.code
    if db.get_setting(key + ":updated") == day:
        return {"cached": True, "products": len(db.top_discounts(sf.code, limit=limit)),
                "categories": len(db.list_top_categories(sf.code)), "dry_run": dry_run}
    async with httpx.AsyncClient(base_url="https://api.apify.com/v2/", timeout=70,
                                 headers={"Authorization": "Bearer " + os.environ["NOTINO_APIFY_TOKEN"]}) as client:
        if not dry_run and not db.get_setting(key + ":run:" + day):
            response = await client.get("users/me/limits")
            response.raise_for_status()
            usage = response.json()["data"]
            if usage["current"]["monthlyUsageUsd"] >= min(5, usage["limits"]["maxMonthlyUsageUsd"]) - 0.18:
                raise RuntimeError("Apify free allowance reserved for Notino")
        rows = await daily_rows(client, day, dry_run, key, "acts/" + actor, cap, payload, limit)
    if not isinstance(rows, list) or not rows:
        raise ValueError("No daily market sample")
    items = {}
    for row in rows:
        result = parse(row, sf)
        if result:
            label, p = result
            items[p.product_id] = label, p
    labels = {label for label, _ in items.values()}
    if not dry_run and items:
        ids = {label: db.upsert_category(sf.code, label, slugify(label), label, 0, None) for label in labels}
        for label, product in items.values():
            product.category_id = ids[label]
        db.upsert_products([p for _, p in items.values()],
                           expirations={pid: int(now.timestamp()) + 86400 for pid in items})
        db.set_setting(key + ":updated", day)
    return {"items": len(rows), "products": len(items), "categories": len(labels),
            "source": "Apify", "dry_run": dry_run, "error": None if items else "no_verified_offers"}

"""Notino Italy fragrance offers. One capped Apify run per UTC day."""
import os
import time
from datetime import datetime, timezone

import httpx

import db
from scraper.base import Storefront, StoreScraper
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import discount_prices

CODE = "notino_it"
BASE = "https://www.notino.it/"
ACTOR = "acts/tsutseisoftware~notino-scraper"
LIMIT = 40
CAP = "0.13"


def parse(rows):
    products = {}
    for row in rows:
        pid = str(row.get("productId") or "")
        url = row.get("url") or ""
        basis = row.get("originalPriceType")
        if (not pid.isdecimal() or not url.startswith(BASE) or not row.get("name")
                or row.get("currency") != "EUR" or row.get("inStock") is not True
                or row.get("priceIsFrom") is not False
                or basis not in ("Recommended", "HistoricalMax")):
            continue
        prices = discount_prices(row.get("price"), row.get("originalPrice"))
        if not prices:
            continue
        price, reference, pct = prices
        path = [part.strip() for part in (row.get("categoryPath") or "").split(">") if part.strip()]
        category = path[1] if len(path) > 1 else "Profumi"
        name = " ".join(str(row[k]) for k in ("brand", "name", "size") if row.get(k))
        image = row.get("imageUrl") or ""
        products[pid] = category, ScrapedProduct(
            product_id=f"{basis}:{pid}", storefront=CODE, name=name[:200], url=url,
            brand=row.get("brand"), image_url=image if image.startswith("https://cdn.notinoimg.com/") else None,
            price=price, original_price=reference, discount_pct=pct, currency="EUR")
    return products


async def fetch(client, day, dry_run):
    run_id = db.get_setting("notino:run:" + day)
    if not run_id:
        # Reserve before POST. A network timeout may still have started a billed run.
        if dry_run or not db.reserve_once("notino:reserved:" + day):
            raise RuntimeError("No Notino run available for today")
        response = await client.post(ACTOR + "/runs", params={"maxTotalChargeUsd": CAP, "timeout": 150},
                                     json={"startUrls": [{"url": BASE + "profumi-scontati/"}],
                                           "maxItems": LIMIT, "includeDetails": True})
        response.raise_for_status()
        run_id = response.json()["data"]["id"]
        db.set_setting("notino:run:" + day, run_id)
    for _ in range(3):
        response = await client.get(f"actor-runs/{run_id}", params={"waitForFinish": 55})
        response.raise_for_status()
        run = response.json()["data"]
        if run["status"] not in ("READY", "RUNNING"):
            break
    if run["status"] != "SUCCEEDED":
        raise RuntimeError("Notino collection did not succeed")
    response = await client.get(f"datasets/{run['defaultDatasetId']}/items", params={"limit": LIMIT})
    response.raise_for_status()
    rows = response.json()
    if not isinstance(rows, list) or not any(
        row.get("currency") == "EUR" and (row.get("url") or "").startswith(BASE)
        and row.get("originalPriceType") in ("Recommended", "HistoricalMax")
        and row.get("originalPrice") and row.get("price") for row in rows
    ):
        raise ValueError("Missing Notino Italy price pairs")
    return rows


class NotinoStore(StoreScraper):
    code = "notino"
    display_name = "Notino"
    storefronts = [Storefront(CODE, "Notino Italy", "EUR", code)]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        if storefront_code != CODE:
            raise ValueError("Unknown Notino market")
        day = datetime.now(timezone.utc).date().isoformat()
        if max_pages_per_category < 1 or db.get_setting("notino:updated") == day:
            return {"products": len(db.top_discounts(CODE, limit=LIMIT)), "categories": len(db.list_top_categories(CODE)),
                    "cached": True, "dry_run": dry_run}
        async with httpx.AsyncClient(base_url="https://api.apify.com/v2/", timeout=70,
                                     headers={"Authorization": "Bearer " + os.environ["NOTINO_APIFY_TOKEN"]}) as client:
            rows = await fetch(client, day, dry_run)
        items = parse(rows)
        categories = sorted({category for category, _ in items.values()})
        if not dry_run:
            ids = {name: db.upsert_category(CODE, name, slugify(name), name, 0, None) for name in categories}
            products = []
            for category, product in items.values():
                product.category_id = ids[category]
                products.append(product)
            expiry = int(time.time()) + 27 * 3600
            db.upsert_products(products, snapshot_store=CODE,
                               expirations={p.product_id: expiry for p in products})
            db.set_setting("notino:updated", day)
        return {"items": len(rows), "products": len(items), "categories": len(categories), "dry_run": dry_run}


if os.environ.get("NOTINO_APIFY_TOKEN"):
    store = NotinoStore()

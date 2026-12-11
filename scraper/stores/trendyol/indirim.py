"""Public Turkish editor offers. Retain the merchant in each original purchase link."""

import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

import db
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import discount_prices

SOURCE = "https://www.indirimuzmani.com/editorun-secimleri/"
VALID_FOR = timedelta(hours=24)


def parse_editor_offers(html, now):
    soup = BeautifulSoup(html, "lxml")
    script = soup.select_one("#gatsby-script-loader")
    marker = "window.pageData="
    if not script or marker not in script.get_text():
        raise ValueError("Missing editor catalogue")
    state, _ = json.JSONDecoder().raw_decode(script.get_text().split(marker, 1)[1])
    if state["path"] != "/editorun-secimleri/":
        raise ValueError("Unexpected editor catalogue")
    data = state["result"]["serverData"]["veri"]
    updated = datetime.fromisoformat(data["guncelleme"].replace("Z", "+00:00"))
    if not timedelta(0) <= now - updated < VALID_FOR or not isinstance(data["liste"], list):
        raise ValueError("Stale or invalid editor catalogue")

    offers = {}
    for row in data["liste"]:
        if (row.get("kaynak") != "TRENDYOL" or row.get("magazaKodu") != "TRENDYOL"
                or row.get("fiyatKaynagi") != "NORMAL" or row.get("indirimDurumu") != "DEVAM"):
            continue
        current = row.get("guncelFiyat")
        if current != row.get("yeniFiyat"):
            continue
        # The editorial percentage can use a historical high. Require both
        # reference prices to independently support the configured floor.
        prices = discount_prices(current, row.get("originalPrice"))
        editorial = discount_prices(current, row.get("eskiFiyat"))
        if not prices or not editorial:
            continue
        sale, was, pct = min(prices, editorial, key=lambda amounts: amounts[1])
        try:
            checked = datetime.fromisoformat(row["durumKontrolTarihi"].replace("Z", "+00:00"))
            age = now - checked
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if not timedelta(0) <= age < VALID_FOR:
            continue
        pid = str(row.get("id", ""))
        raw = row.get("url") or ""
        url = "https://" + raw if raw.startswith("www.trendyol.com/") else raw
        location = urlsplit(url)
        if (location.scheme != "https" or location.netloc != "www.trendyol.com"
                or not pid.isascii() or not pid.isdecimal() or not location.path.endswith("-p-" + pid)
                or location.path.startswith("/en/")):
            continue
        category, name = row.get("categoryName"), row.get("name")
        if not isinstance(category, str) or not category.strip() or not isinstance(name, str) or not name.strip():
            continue
        product = ScrapedProduct(product_id=pid, storefront="trendyol_tr", name=name[:200], url=url,
                                 brand=row.get("marka"), image_url=row.get("imageUrl"), price=sale,
                                 original_price=was, discount_pct=pct, currency="TL")
        offers[pid] = product, category.strip(), int((checked + VALID_FOR).timestamp())
    return offers


async def scrape_editor_offers(sf, *, dry_run):
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(SOURCE)
        response.raise_for_status()
    offers = parse_editor_offers(response.text, datetime.now(timezone.utc))
    categories = {category for _, category, _ in offers.values()}
    if not dry_run:
        ids = {category: db.upsert_category(sf.code, category, slugify(category), category, 0, None)
               for category in categories}
        for product, category, _ in offers.values():
            product.category_id = ids[category]
        db.upsert_products([p for p, _, _ in offers.values()], snapshot_store=sf.code,
                           expirations={pid: item[2] for pid, item in offers.items()})
    return {"products": len(offers), "categories": len(categories), "dry_run": dry_run,
            "source": "İndirim Uzmanı"}

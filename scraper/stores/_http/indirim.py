"""Public Turkish editor offers. Retain the merchant in each original purchase link."""

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup

import db
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from . import discount_prices

SOURCE = "https://www.indirimuzmani.com/editorun-secimleri/"
VALID_FOR = timedelta(hours=24)
logger = logging.getLogger("scraper.editor")
MARKETS = {
    "trendyol_tr": ("TRENDYOL", "www.trendyol.com", "TL"),
    "hepsiburada_tr": ("HEPSIBURADA", "www.hepsiburada.com", "TRY"),
    "n11_tr": ("N11", "www.n11.com", "TRY"),
}


def _read_catalogue(html, now):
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

    return data["liste"]


def _parse_offers(rows, now, market):
    source, host, currency = MARKETS[market]
    price_sources = (None, "", "NORMAL") if market == "n11_tr" else ("NORMAL",)
    offers = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if (row.get("kaynak") != source or row.get("magazaKodu") != source
                or row.get("fiyatKaynagi") not in price_sources or row.get("indirimDurumu") != "DEVAM"):
            continue
        if market == "n11_tr" and (row.get("exstraKampanya") or row.get("promotionName")):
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
        raw = row.get("url")
        if not isinstance(raw, str):
            continue
        url = "https://" + raw if raw.startswith(host + "/") else raw
        location = urlsplit(url)
        if location.scheme != "https" or location.netloc != host:
            continue
        if market == "trendyol_tr":
            if (not pid.isascii() or not pid.isdecimal() or not location.path.endswith("-p-" + pid)
                    or location.path.startswith("/en/")):
                continue
        elif market == "hepsiburada_tr":
            sku, _, seller = pid.partition("-")
            match = re.search(r"-(?:p|pm)-([A-Z0-9]+)$", location.path)
            if (not match or match[1] != sku or not seller
                    or parse_qs(location.query).get("magaza") != [seller]):
                continue
        else:
            # N11's seller listing ID differs from the product-group ID in
            # the purchase URL. Retain the original seller-scoped link.
            sellers = parse_qs(location.query).get("magaza", [])
            if (not pid.isascii() or not pid.isdecimal()
                    or not re.fullmatch(r"/urun/[^/]+-[0-9]+", location.path)
                    or len(sellers) != 1 or not sellers[0].strip()):
                continue
        category, name = row.get("categoryName"), row.get("name")
        if not isinstance(category, str) or not category.strip() or not isinstance(name, str) or not name.strip():
            continue
        product = ScrapedProduct(product_id=pid, storefront=market, name=name[:200], url=url,
                                 brand=row.get("marka"), image_url=row.get("imageUrl"), price=sale,
                                 original_price=was, discount_pct=pct, currency=currency)
        offers[pid] = product, category.strip(), int((checked + VALID_FOR).timestamp())
    return offers


def parse_editor_offers(html, now, *, market="trendyol_tr"):
    return _parse_offers(_read_catalogue(html, now), now, market)


async def _read_current():
    async with httpx.AsyncClient(timeout=20) as client:
        for attempt in range(2):
            response = await client.get(SOURCE)
            response.raise_for_status()
            now = datetime.now(timezone.utc)
            try:
                rows = _read_catalogue(response.text, now)
                break
            except KeyError:
                if attempt:
                    raise
                logger.warning("Editor catalogue returned incomplete data. Retrying once.")
                await asyncio.sleep(2)
    return rows, now


async def scrape_editor_offers(sf, *, dry_run):
    try:
        rows, now = await _read_current()
    except (httpx.HTTPError, KeyError, ValueError):
        if sf.code not in ("hepsiburada_tr", "n11_tr"):
            raise
        from ..lcwaikiki.combup import scrape
        return await scrape(market=sf.code, dry_run=dry_run)
    offers = _parse_offers(rows, now, sf.code)
    if not offers and sf.code in ("hepsiburada_tr", "n11_tr"):
        from ..lcwaikiki.combup import scrape
        result = await scrape(market=sf.code, dry_run=dry_run)
        if result["products"]:
            return result
    source = MARKETS[sf.code][0]
    items = [row for row in rows if isinstance(row, dict)
             and row.get("kaynak") == source and row.get("magazaKodu") == source]
    categories = {row["categoryName"].strip() for row in items
                  if isinstance(row.get("categoryName"), str) and row["categoryName"].strip()}
    if sf.code == "trendyol_tr":
        categories = {category for _, category, _ in offers.values()}
    if not dry_run:
        ids = {category: db.upsert_category(sf.code, category, slugify(category), category, 0, None)
               for category in categories}
        for product, category, _ in offers.values():
            product.category_id = ids[category]
        db.upsert_products([p for p, _, _ in offers.values()], snapshot_store=sf.code,
                           expirations={pid: item[2] for pid, item in offers.items()})
    return {"products": len(offers), "categories": len(categories), "items": len(items), "dry_run": dry_run,
            "source": "İndirim Uzmanı"}

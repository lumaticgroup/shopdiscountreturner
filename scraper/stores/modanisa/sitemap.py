"""Bounded rotation through the public sitemap during listing outages."""
import asyncio
import re
import time
from urllib.parse import urlsplit
from xml.etree import ElementTree

import httpx
from bs4 import BeautifulSoup

import db
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import discount_prices
from .api import _COUNTRY


def amount(text, currency):
    if currency == "USD" and re.fullmatch(r"[\d,]+\.\d{2} USD", text):
        return text[:-4].replace(",", "")
    if currency == "TRY" and re.fullmatch(r"[\d.]+,\d{2} TL", text):
        return text[:-3].replace(".", "").replace(",", ".")
    return None


def parse(html, sf, url, labels=None):
    country = _COUNTRY.search(html)
    soup = BeautifulSoup(html, "lxml")
    info = soup.select_one(".productPriceInfo")
    if not country or country[1] != sf.country_id or not info:
        return None
    if not info.select_one('[itemprop="availability"][content="in_stock"]'):
        return None
    sku = info.select_one('[itemprop="identifier"]')
    value = info.select_one('[itemprop="price"]')
    if not sku or not value or not info.select_one(f'[itemprop="currency"][content="{sf.price_currency}"]'):
        return None
    pid = sku.get("content", "").removeprefix("sku:")
    if not pid.isdecimal() or not soup.select_one(f'[data-product-id="{pid}"]'):
        return None
    main = amount(value.get_text(strip=True), sf.price_currency)
    previous = info.select(".productPriceInfo-alternatePrice bdi")
    promo = info.select_one(".productPriceInfo-campaignText")
    text = promo.get_text(" ", strip=True) if promo else ""
    if len(previous) == 1:
        prices = discount_prices(main, amount(previous[0].get_text(strip=True), sf.price_currency))
    elif sf.price_currency == "TRY" and "productPriceInfo--strikeOutFirstPrice" in info.get("class", []):
        match = re.fullmatch(r"%(\d+) İNDİRİMLİ ([\d.,]+ TL)", text)
        prices = discount_prices(amount(match[2], "TRY"), main) if match else None
        if prices and abs(prices[2] - int(match[1])) > 1:
            return None
    else:
        return None
    def meta(key):
        tag = soup.select_one(f'meta[property="og:{key}"]')
        return tag.get("content", "") if tag else ""
    if not meta("title") or meta("url") != url:
        return None
    trail = soup.select('[class*="breadcrumb"] a')
    category = trail[-1].get_text(strip=True) if len(trail) > 1 else "Featured"
    if labels is not None and main and category:
        labels.add(category[:80])
    if not prices or not category:
        return None
    return category[:80], ScrapedProduct(
        product_id=pid, storefront=sf.code, name=meta("title")[:200], url=url,
        price=prices[0], original_price=prices[1], discount_pct=prices[2], currency=sf.currency,
        image_url=meta("image") if meta("image").startswith("https://fns.modanisa.com/") else None)


def locations(response):
    response.raise_for_status()
    return [n.text for n in ElementTree.fromstring(response.content).findall("./*/{*}loc") if n.text]


async def collect(store, sf, dry_run):
    lang = "TR" if sf.code == "modanisa_tr" else "EN"
    key = sf.code + ":detail_offset"
    async with httpx.AsyncClient(follow_redirects=True, timeout=25) as client:
        await store.prepare(client, sf)
        index = locations(await client.get(sf.base_url + "/sitemap.xml"))
        prefix = sf.base_url + "/feeds/sitemaps/sitemap_product_" + lang + "_"
        maps = [u for u in index if re.fullmatch(re.escape(prefix) + r"\d+\.xml", u)]
        if not maps:
            raise ValueError("Modanisa sitemap index missing")
        maps.sort(key=lambda u: int(u[len(prefix):-4]), reverse=True)
        offset = int(db.get_setting(key, "0"))
        current = maps[(offset // 16) % len(maps)]
        urls = [u for u in locations(await client.get(current))
                if u.startswith(sf.base_url + "/") and urlsplit(u).path.endswith(".html")
                and urlsplit(u).path.startswith("/en/") == (lang == "EN")]
        if not urls:
            raise ValueError("No Modanisa product URLs")
        start = ((offset // 16) // len(maps) * 16) % len(urls)
        batch = (urls[start:] + urls[:start])[:16]
        verified = {}
        labels = set()

        async def visit(url):
            try:
                r = await client.get(url, timeout=10)
            except (httpx.TimeoutException, httpx.NetworkError):
                return
            if r.status_code in (429, 403):
                r.raise_for_status()
            if r.status_code == 200 and str(r.url) == url:
                result = parse(r.text, sf, url, labels)
                if result:
                    verified[result[1].product_id] = result
        for i in range(0, len(batch), 2):
            await asyncio.gather(*(visit(u) for u in batch[i:i+2]))
            await asyncio.sleep(0.6)

    if not dry_run:
        db.set_setting(key, str(offset + 16))
        ids = {label: db.upsert_category(sf.code, label, slugify(label), label, 0, None) for label in labels}
        for label, p in verified.values():
            p.category_id = ids[label]
        db.upsert_products([p for _, p in verified.values()],
                           expirations={pid: int(time.time()) + 86400 for pid in verified})
    return {"items": len(batch), "products": len(verified), "categories": len(labels),
            "source": "Modanisa sitemap", "dry_run": dry_run,
            "error": None if labels else "no_verified_offers"}

"""Turkish offers cross-checked against Combup's public product pages."""

import re
from datetime import datetime, timedelta, timezone

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

import db
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import discount_prices
from .._http.jsonld import structured_objects

BASE = "https://combup.com"
MARKETS = {
    "lcwaikiki_tr": ("LC Waikiki", r"https://www\.lcw\.com/[a-z0-9-]+-o-(\d+)"),
    "hepsiburada_tr": ("Hepsiburada", r"https://www\.hepsiburada\.com/[a-z0-9-]+-p-([A-Z0-9]+)"),
    "n11_tr": ("n11", r"https://www\.n11\.com/urun/[a-z0-9-]+-(\d+)\?magaza=[a-zA-Z0-9_-]+"),
}
TR = timezone(timedelta(hours=3))


def _text(node, selector):
    el = node.select_one(selector)
    return el.get_text(" ", strip=True) if el else ""


def _amount(label):
    value = re.fullmatch(r"(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})\s*TL", label)
    return float(value[1].replace(".", "") + "." + value[2]) if value else None


def _prices(node):
    # The badge compares against the historical low, not the crossed-out price.
    return discount_prices(_amount(_text(node, ".prices .price, .prices .ind-now-price")),
                           _amount(_text(node, ".prices s.old")))


def listing(html, now, market="lcwaikiki_tr"):
    soup = BeautifulSoup(html, "lxml")
    match = re.search(r"son güncelleme (bugün|dün) (\d{2}):(\d{2})", soup.get_text(" ", strip=True))
    if not match:
        raise ValueError("Combup update time missing")
    now = now.astimezone(TR)
    published = now.replace(hour=int(match[2]), minute=int(match[3]), second=0, microsecond=0)
    if match[1] == "dün":
        published -= timedelta(days=1)
    expiry = published + timedelta(hours=12)
    if not published <= now < expiry:
        raise ValueError("Stale Combup listing")
    cards = {}
    for card in soup.select("a.ind-deal-link[data-id][href]"):
        pid = card["data-id"]
        if (not pid.isdecimal() or card["href"] != "/indirim-gercek-mi/u/" + pid
                or _text(card, ".ind-deal-store") != MARKETS[market][0]):
            continue
        name = _text(card, ".ind-deal-name")
        if name and _amount(_text(card, ".prices .price")):
            cards[pid] = name, _prices(card), _text(card, ".promo")
    if not cards:
        raise ValueError("No matching Combup product cards")
    return cards, int(expiry.timestamp())


def history(html, pid, card, market="lcwaikiki_tr"):
    soup = BeautifulSoup(html, "lxml")
    name, prices, promo = card
    if (not prices or promo not in ("", "sepette") or _prices(soup) != prices
            or _text(soup, ".ind-price .promo") != promo):
        return None
    paths = {a["href"] for a in soup.select('a[href^="/urun/"]')
             if re.fullmatch(r"/urun/" + pid + r"-[a-z0-9-]+", a["href"])}
    links = {a["href"] for a in soup.select("a[href]")
             if re.fullmatch(MARKETS[market][1], a["href"])}
    if len(paths) == len(links) == 1:
        return paths.pop(), links.pop()
    return None


def detail(html, card, path, url, market="lcwaikiki_tr"):
    soup = BeautifulSoup(html, "lxml")
    name, prices, promo = card
    obj = next(structured_objects(soup, "Product"), {})
    offer = obj.get("offers") or {}
    info = soup.select_one(".info")
    if (not info or not prices or not isinstance(offer, dict) or obj.get("url") != BASE + path
            or obj.get("name") != name or offer.get("url") != url
            or offer.get("priceCurrency") != "TRY" or offer.get("price") != prices[0]
            or offer.get("availability") != "https://schema.org/InStock"
            or (offer.get("seller") or {}).get("name") != MARKETS[market][0]
            or _prices(info) != prices or _text(info, ".price-row .promo") != promo
            or promo not in ("", "sepette") or not info.select_one(".stock.ok")):
        return None
    category = obj.get("category")
    if not isinstance(category, str) or not category.strip():
        return None
    sale, was, pct = prices
    image = next(iter(obj.get("image") or []), "")
    match = re.fullmatch(MARKETS[market][1], url)
    if not match:
        return None
    prefix = "lcw" if market == "lcwaikiki_tr" else "combup"
    return category.strip(), ScrapedProduct(
        product_id=prefix + ("-cart:" if promo else "-offer:") + match[1],
        storefront=market, name=name[:200], brand=_text(info, ".p-brand"), url=url,
        image_url=image if image.startswith("https://img-lcwaikiki.mncdn.com/") else None,
        price=sale, original_price=was, discount_pct=pct, currency="TRY",
    )


async def _read(page, path, selector):
    response = await page.goto(BASE + path, wait_until="domcontentloaded", timeout=20000)
    if not response or not response.ok:
        raise ValueError("Combup request failed")
    await page.wait_for_selector(selector, state="attached", timeout=10000)
    if page.url != BASE + path:
        raise ValueError("Unexpected Combup redirect")
    return await page.content()


async def scrape(*, dry_run, market="lcwaikiki_tr"):
    verified = {}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            html = await _read(page, "/indirim-gercek-mi/" + market.removesuffix("_tr"), ".ind-deal-link")
            cards, expiry = listing(html, datetime.now(TR), market)
            for pid, card in cards.items():
                if not card[1] or card[2] not in ("", "sepette"):
                    continue
                html = await _read(page, "/indirim-gercek-mi/u/" + pid, ".ind-price")
                target = history(html, pid, card, market)
                if not target:
                    continue
                path, url = target
                html = await _read(page, path, ".info .price-row")
                result = detail(html, card, path, url, market)
                if result:
                    verified[url] = result
        finally:
            await browser.close()
    if not verified and any(card[1] for card in cards.values()):
        raise ValueError("No qualifying Combup offers could be verified")
    categories = {label for label, _ in verified.values()}
    if not dry_run:
        ids = {name: db.upsert_category(market, name, slugify(name), name, 0, None)
               for name in categories}
        for label, product in verified.values():
            product.category_id = ids[label]
        products = [p for _, p in verified.values()]
        db.upsert_products(products, snapshot_store=market,
                           expirations={p.product_id: expiry for p in products})
    return {"items": len(cards), "products": len(verified), "categories": len(categories),
            "source": "Combup", "dry_run": dry_run}

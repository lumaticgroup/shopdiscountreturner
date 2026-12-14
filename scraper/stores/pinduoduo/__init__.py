"""Pinduoduo China mobile recommendations. Compare two-person and solo prices."""

import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup

import db
from scraper.base import StoreScraper
from scraper.categories import slugify
from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, _get_listing, discount_prices

BASE = "https://mobile.yangkeduo.com"
DEPARTMENTS = {
    "Fashion": ("鞋", "袜", "衫", "裙", "裤", "外套", "内衣", "羽绒", "背包", "手袋", "帽子"),
    "Beauty & Care": ("沐浴", "洗发", "护肤", "面膜", "牙膏", "发绳", "头绳", "口红", "香水"),
    "Home": ("收纳", "餐具", "餐勺", "地垫", "沙发", "水果盒", "被套", "对联", "床单", "锅"),
    "Food & Drinks": ("饮料", "果汁", "豆角", "蔬菜", "零食", "饼干", "藻类", "牛奶", "咖啡"),
    "Toys & Accessories": ("车模", "玩具", "车挂", "手办", "积木"),
}


def department(row):
    category = row.get("dislike_reason") or {}
    label = (category.get("dislike_cat") or {}).get("tips") or ""
    for text in (label, row["goods_name"]):
        for name, tokens in DEPARTMENTS.items():
            if any(token in text for token in tokens):
                return name
    return "Other"


def parse_page(html):
    soup = BeautifulSoup(html, "lxml")
    script = next((s.get_text() for s in soup.select("script") if "window.rawData=" in s.get_text()), "")
    if not script:
        raise ValueError("Missing Pinduoduo catalogue")
    state, _ = json.JSONDecoder().raw_decode(script.split("window.rawData=", 1)[1].lstrip())
    rows = state["stores"]["store"]["mainListProps"]["goodsList"]
    visible = {node.get_text(strip=True): node for node in soup.select("span")}
    items = {}
    for entry in rows:
        row = entry.get("data") or {}
        group = row.get("group") or {}
        pid = str(row.get("goods_id", ""))
        name = row.get("goods_name")
        link = urlsplit(row.get("link_url") or "")
        if (not pid.isdecimal() or not name or link.netloc or link.scheme or link.path != "goods.html"
                or parse_qs(link.query).get("goods_id") != [pid] or row.get("is_app") != 0
                or row.get("is_assist") != 0 or group.get("customer_num") != 2):
            continue
        solo, pair = row.get("normal_price"), group.get("price")
        if not all(type(v) is int and v > 0 for v in (solo, pair)):
            continue
        title = visible.get(name)
        expected = f"{pair / 100:.2f}".rstrip("0").rstrip(".")
        if not title or len(list(title.parents)) < 3 or expected not in title.parent.parent.parent.stripped_strings:
            continue
        category = department(row)
        items[pid] = category, None
        prices = discount_prices(pair / 100, solo / 100)
        if not prices:
            continue
        sale, was, pct = prices
        image = row.get("thumb_url") or ""
        items[pid] = category, ScrapedProduct(
            product_id=pid, storefront="pinduoduo_cn", name=name[:200],
            url=f"{BASE}/goods.html?goods_id={pid}",
            image_url=image if image.startswith("https://img.pddpic.com/") else None,
            price=sale, original_price=was, discount_pct=pct, currency="CNY",
        )
    if not items:
        raise ValueError("No verified Pinduoduo group prices")
    return items


class PinduoduoStore(StoreScraper):
    code = "pinduoduo"
    display_name = "Pinduoduo"
    storefronts = [HTTPStorefront(
        code="pinduoduo_cn", display_name="Pinduoduo China · Group Buy", currency="CNY",
        store_code=code, base_url=BASE, listings=(("Group Buy", "/"),),
    )]

    async def scrape(self, storefront_code, *, max_pages_per_category, concurrency, dry_run=False):
        if storefront_code != "pinduoduo_cn":
            raise ValueError("Unknown Pinduoduo market")
        items = {}
        if max_pages_per_category > 0:
            async with httpx.AsyncClient(timeout=30) as client:
                response = await _get_listing(client, BASE + "/")
                items = parse_page(response.text)
        categories = {name for name, _ in items.values()}
        products = [product for _, product in items.values() if product]
        if items and not dry_run:
            ids = {name: db.upsert_category(storefront_code, name, slugify(name), name, 0, None)
                   for name in categories}
            for product in products:
                product.category_id = ids[items[product.product_id][0]]
            expiry = int(time.time()) + 86400
            db.upsert_products(products, snapshot_store=storefront_code,
                               expirations={p.product_id: expiry for p in products})
        return {"items": len(items), "products": len(products), "categories": len(categories),
                "dry_run": dry_run}


store = PinduoduoStore()

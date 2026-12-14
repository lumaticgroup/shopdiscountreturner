"""Azadea UAE sale listings, matched to the available colour and size."""

from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from .._http import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices
from scraper.models import ScrapedProduct

BASE = "https://www.azadea.com"
PAGE_SIZE = 12


def available_size(card, url):
    for link in card.select(".sizes-tile a[href]"):
        size = link.select_one(".size-text")
        href = absolute_url(link["href"], BASE)
        if not size or not size.get_text(strip=True) or not href or href.split("?")[0] != url:
            continue
        if link.find_parent(class_=["disabled", "unavailable"]) or link.get("aria-disabled") == "true":
            continue
        if {"disabled", "unavailable"} & set(link.get("class", [])):
            continue
        if any(k.endswith("_size") for k in parse_qs(urlsplit(href).query)):
            return href, size.get_text(strip=True)
    return None


class AzadeaStore(HTTPListingStore):
    code = "azadea"
    display_name = "Azadea"
    snapshot = True
    storefronts = [HTTPStorefront(
        code="azadea_uae", display_name="Azadea UAE", currency="AED",
        store_code=code, base_url=BASE, listings=(
            ("Women", "/en/offers/womens-sale?start=0&sz=12"),
            ("Men", "/en/offers/mens-sale?start=0&sz=12"),
            ("Sports", "/en/deals/end-of-season-sale/sports?start=0&sz=12"),
        ),
    )]

    def parse_page(self, html, sf, url):
        cards = BeautifulSoup(html, "lxml").select("div.product[data-pid]")
        items, products = set(), []
        for card in cards:
            pid = card["data-pid"]
            title = card.select_one("h2 a[href]")
            link = absolute_url(title["href"], BASE) if title else None
            if not pid or not link or not link.startswith(BASE + "/en/") or not link.endswith("/" + pid + ".html"):
                continue
            current = card.select_one(".price-default .sales .value[content]")
            original = card.select_one(".price-default del[content]")
            if not current or "AED" not in current.get_text():
                continue
            items.add(pid)
            if not original or "AED" not in original.get_text():
                continue
            prices = discount_prices(current["content"], original["content"])
            choice = available_size(card, link)
            name = title.get_text(" ", strip=True)
            if not prices or not choice or not name:
                continue
            sale, was, pct = prices
            image = card.select_one("img[data-src]")
            brand = card.select_one("a.text-uppercase")
            products.append(ScrapedProduct(
                product_id=pid, storefront=sf.code, name=f"{name} · {choice[1]}"[:200],
                brand=brand.get_text(strip=True) if brand else None, url=choice[0],
                image_url=absolute_url(image["data-src"], BASE) if image else None,
                price=sale, original_price=was, discount_pct=pct, currency=sf.currency,
            ))
        if not items:
            raise ValueError("Missing Azadea UAE price cards")
        location = urlsplit(url)
        start = int(parse_qs(location.query).get("start", ["0"])[0])
        following = None
        if len(cards) >= PAGE_SIZE:
            following = location._replace(query=f"start={start + PAGE_SIZE}&sz={PAGE_SIZE}").geturl()
        return ListingPage(products, items, following)


store = AzadeaStore()

"""LC Waikiki listing and embedded product-detail parsers."""

import html as html_lib
import json
import re
from typing import Optional

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, absolute_url, discount_prices
from .._http.detail import DetailListingPage, ListingProductRef

_DETAIL_RE = re.compile(
    r"modelItemShowedOnModelPage\s*:\s*\"(?P<data>(?:\\.|[^\"\\])*)\"",
)
_NUMBER_RE = re.compile(r"[-+]?\d[\d.,]*")


def parse_listing(html: str, sf: HTTPStorefront, url: str) -> DetailListingPage:
    soup = BeautifulSoup(html, "lxml")
    cards = soup.select(".product-card")
    if not cards:
        raise ValueError(f"{sf.code}: LCW product cards missing (blocked or changed page)")

    refs: list[ListingProductRef] = []
    for card in cards:
        link = card.select_one("a[data-optionid][href]") or card.select_one("a[href]")
        href = link.get("href") if link else None
        option_id = link.get("data-optionid") if link else None
        name_node = card.select_one(".product-description")
        image = card.select_one("img.product-image-swipable__image")
        product_url = absolute_url(href, sf.base_url)
        name = name_node.get_text(" ", strip=True) if name_node else ""
        if not option_id or not product_url or not name:
            continue
        refs.append(ListingProductRef(
            product_id=str(option_id),
            name=name[:200],
            url=product_url,
            image_url=absolute_url(image.get("src") if image else None, sf.base_url),
            brand=_text(card.select_one(".product-brand")),
        ))

    next_link = soup.select_one('a[rel="next"][href]')
    next_url = next_link.get("href") if next_link else None
    return DetailListingPage(refs, next_url)


def parse_detail(
    html: str,
    sf: HTTPStorefront,
    ref: ListingProductRef,
) -> Optional[ScrapedProduct]:
    match = _DETAIL_RE.search(html)
    if match is None:
        raise ValueError("LCW embedded price record missing")
    try:
        payload = json.loads(html_lib.unescape(match.group("data")))
    except json.JSONDecodeError as exc:
        raise ValueError("LCW embedded price record is invalid") from exc

    if payload.get("CURRENCY") != "TL":
        raise ValueError("LCW detail returned unexpected currency")
    sale = _number(payload.get("PRODUCTPRICE"))
    original = _number(payload.get("PRODUCTOLDPRICE"))
    prices = discount_prices(sale, original)
    if not prices:
        return None
    if payload.get("PRODUCTSTOCK") in ("0", 0, "0.0"):
        return None

    price, was, pct = prices
    return ScrapedProduct(
        product_id=str(payload.get("PRODUCTID") or ref.product_id),
        storefront=sf.code,
        name=ref.name,
        url=ref.url,
        brand=payload.get("PRODUCTBRANDNAME") or ref.brand,
        image_url=ref.image_url,
        price=price,
        original_price=was,
        discount_pct=pct,
        currency=sf.currency,
    )


def _text(node) -> Optional[str]:
    if node is None:
        return None
    value = node.get_text(" ", strip=True)
    return value or None


def _number(value) -> Optional[float]:
    if value is None:
        return None
    match = _NUMBER_RE.search(str(value).replace("\xa0", " "))
    if not match:
        return None
    number = match[0]
    if "," in number:
        number = number.replace(".", "").replace(",", ".")
    try:
        return float(number)
    except ValueError:
        return None

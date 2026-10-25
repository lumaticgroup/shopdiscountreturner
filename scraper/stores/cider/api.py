"""Parse Cider's public sale collection cards."""

import re
from typing import Optional
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, ListingPage, absolute_url, discount_prices

_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _amount(node) -> Optional[float]:
    if node is None:
        return None
    match = _NUMBER_RE.search(node.get_text(" ", strip=True))
    if not match:
        return None
    try:
        return float(match[0].replace(",", ""))
    except ValueError:
        return None


def _product_id(href: str) -> Optional[str]:
    path = urlsplit(href).path.rstrip("/")
    if not path:
        return None
    candidate = path.rsplit("-", 1)[-1]
    return candidate if candidate.isdigit() else None


def parse_listing(html: str, sf: HTTPStorefront, url: str) -> ListingPage:
    soup = BeautifulSoup(html, "lxml")
    cards = soup.select(".product-item")
    if not cards:
        raise ValueError(f"{sf.code}: sale listing missing (blocked or changed page)")

    products: list[ScrapedProduct] = []
    raw_ids: set[str] = set()
    for card in cards:
        link = card.select_one("a.cider-link[href]")
        href = link.get("href") if link else None
        product_id = _product_id(href or "")
        if not product_id:
            continue
        raw_ids.add(product_id)

        name_node = card.select_one(".product-item-name")
        sale_node = card.select_one(".product-item-main-price")
        original_node = card.select_one(".product-item-origin-price")
        image_node = card.select_one(".cider-image[data-img]")
        name = name_node.get_text(" ", strip=True) if name_node else ""
        product_url = absolute_url(href, sf.base_url)
        prices = discount_prices(_amount(sale_node), _amount(original_node))
        if not name or not product_url or not prices:
            continue

        price, original, pct = prices
        products.append(ScrapedProduct(
            product_id=product_id,
            storefront=sf.code,
            name=name[:200],
            url=product_url,
            image_url=absolute_url(
                image_node.get("data-img") if image_node else None,
                sf.base_url,
            ),
            price=price,
            original_price=original,
            discount_pct=pct,
            currency=sf.currency,
        ))

    return ListingPage(products, raw_ids)

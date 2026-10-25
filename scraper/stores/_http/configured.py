"""Configurable HTML listing flow for stores with stable product-card markup.

This keeps store modules declarative while still requiring every product to
have a real id, URL, and visible current/original price pair.  It deliberately
does not treat sale badges, coupon text, or a sale URL as a discount.
"""

import re
from dataclasses import dataclass
from typing import Optional

from scraper.base import Storefront
from scraper.models import ScrapedProduct

from . import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices


@dataclass(frozen=True)
class CSSListingConfig:
    card_selector: str
    product_id_attr: Optional[str] = None
    product_id_pattern: Optional[str] = None
    name_selector: str = ""
    url_selector: str = "a[href]"
    image_selector: Optional[str] = None
    price_selector: str = ""
    original_price_selector: str = ""
    brand_selector: Optional[str] = None
    next_selector: Optional[str] = None


class ConfiguredHTMLStore(HTTPListingStore):
    """Shared parser-backed store for compatible server-rendered listings."""

    _storefronts: tuple[HTTPStorefront, ...] = ()
    _configs: dict[str, CSSListingConfig] = {}

    @property
    def storefronts(self) -> list[Storefront]:
        return list(self._storefronts)

    def parse_page(self, html: str, sf: HTTPStorefront, url: str) -> ListingPage:
        return parse_css_listing(html, sf, url, self._configs[sf.code])


def parse_css_listing(
    html: str,
    sf: HTTPStorefront,
    url: str,
    config: CSSListingConfig,
) -> ListingPage:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    cards = soup.select(config.card_selector)
    if not cards:
        raise ValueError(f"{sf.code}: product cards missing (blocked or changed page)")

    products: list[ScrapedProduct] = []
    raw_ids: set[str] = set()
    for card in cards:
        link = card.select_one(config.url_selector) if config.url_selector else None
        href = _value(link, "href")
        product_id = _product_id(card, href, config)
        if not product_id:
            continue
        raw_ids.add(product_id)

        name = _value(card.select_one(config.name_selector)) if config.name_selector else None
        product_url = absolute_url(href, sf.base_url)
        price = _number(_value(card.select_one(config.price_selector)))
        original = _number(_value(card.select_one(config.original_price_selector)))
        prices = discount_prices(price, original)
        if not name or not product_url or not prices:
            continue

        sale, was, pct = prices
        image = card.select_one(config.image_selector) if config.image_selector else None
        brand = _value(card.select_one(config.brand_selector)) if config.brand_selector else None
        products.append(ScrapedProduct(
            product_id=product_id,
            storefront=sf.code,
            name=name[:200],
            url=product_url,
            brand=brand,
            image_url=absolute_url(_value(image, "src"), sf.base_url),
            price=sale,
            original_price=was,
            discount_pct=pct,
            currency=sf.currency,
        ))

    next_url = None
    if config.next_selector:
        next_link = soup.select_one(config.next_selector)
        next_url = _value(next_link, "href") if next_link else None
    return ListingPage(products, raw_ids, next_url)


def _product_id(card, href: Optional[str], config: CSSListingConfig) -> Optional[str]:
    if config.product_id_attr:
        value = card.get(config.product_id_attr)
        if value:
            return str(value).strip()
    if config.product_id_pattern and href:
        match = re.search(config.product_id_pattern, href)
        if match:
            return match[1]
    return None


def _value(node, attr: Optional[str] = None) -> Optional[str]:
    if node is None:
        return None
    value = node.get(attr) if attr else node.get_text(" ", strip=True)
    if not isinstance(value, str):
        return None
    value = value.replace("\xa0", " ").strip()
    return value or None


_NUMBER_RE = re.compile(r"[-+]?\d[\d.,]*")


def _number(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    match = _NUMBER_RE.search(value)
    if not match:
        return None
    number = match[0]
    if "," in number and "." in number:
        if number.rfind(",") > number.rfind("."):
            number = number.replace(".", "").replace(",", ".")
        else:
            number = number.replace(",", "")
    elif "," in number:
        tail = number.rsplit(",", 1)[1]
        number = number.replace(",", ".") if len(tail) == 2 else number.replace(",", "")
    try:
        return float(number)
    except ValueError:
        return None

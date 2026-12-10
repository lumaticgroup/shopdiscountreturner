"""Parse Amazon Goldbox deal cards and embedded deal-widget listings."""

import json
import re
from typing import Optional

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct
from .._http import ListingPage, HTTPStorefront, absolute_url, discount_prices

_ASIN_RE = re.compile(r"/dp/([A-Z0-9]{10})", re.IGNORECASE)
_NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def _amount(node) -> Optional[float]:
    if node is None:
        return None
    text = node.get_text(" ", strip=True).replace("\xa0", " ")
    match = _NUMBER_RE.search(text)
    if not match:
        return None
    try:
        return float(match[0].replace(",", ""))
    except ValueError:
        return None


def _image_url(card, base_url: str) -> Optional[str]:
    image = card.select_one("img.dcl-dynamic-image")
    if image is None:
        return None
    raw = image.get("data-a-dynamic-image")
    if raw:
        try:
            candidates = json.loads(raw)
            if isinstance(candidates, dict) and candidates:
                raw = max(
                    candidates,
                    key=lambda url: candidates[url][0] * candidates[url][1],
                )
        except (TypeError, ValueError, KeyError, IndexError):
            raw = image.get("src")
    return absolute_url(raw or image.get("src"), base_url)


def parse_listing(html: str, sf: HTTPStorefront, url: str) -> ListingPage:
    soup = BeautifulSoup(html, "lxml")
    cards = soup.select(".dcl-product-wrapper[data-csa-c-item-id]")
    if not cards:
        return _parse_embedded_deals(html, sf)

    products: list[ScrapedProduct] = []
    raw_ids: set[str] = set()
    for card in cards:
        link = card.select_one("a.dcl-product-link[href]")
        href = link.get("href") if link else None
        match = _ASIN_RE.search(href or "")
        if not match:
            item_id = card.get("data-csa-c-item-id", "")
            match = _ASIN_RE.search(item_id)
        if not match:
            continue

        product_id = match[1].upper()
        raw_ids.add(product_id)
        name_node = card.select_one(".dcl-product-label")
        sale_node = card.select_one(".dcl-product-price-new .a-offscreen")
        original_node = card.select_one(".dcl-product-price-old .a-offscreen")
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
            image_url=_image_url(card, sf.base_url),
            price=price,
            original_price=original,
            discount_pct=pct,
            currency=sf.currency,
        ))

    return ListingPage(products, raw_ids)


def _parse_embedded_deals(html: str, sf: HTTPStorefront) -> ListingPage:
    """Parse Amazon's newer ``discount-asin-grid`` widget payload.

    Amazon.com.tr currently renders the Goldbox cards from an inline
    ``assets.mountWidget`` JSON object instead of the older ``dcl-*`` DOM
    cards used by Amazon.ae.  The payload contains a product search response
    with real current and basis prices, so it is safe to use for discounts.
    """
    marker = "assets.mountWidget('"
    products = None
    soup = BeautifulSoup(html, "lxml")
    for script in soup.find_all("script"):
        text = script.get_text()
        if marker not in text or '"productSearchResponse"' not in text:
            continue
        try:
            start = text.index(",", text.index(marker)) + 1
            raw = _balanced_json(text, start)
            payload = json.loads(raw)
        except (ValueError, json.JSONDecodeError):
            continue
        candidate = payload.get("productSearchResponse", {}).get("products")
        if isinstance(candidate, list):
            currency = payload.get("currencyIsoCode")
            if currency and currency != sf.currency:
                raise ValueError(f"{sf.code}: unexpected offer currency")
            products = candidate
            break

    if not products:
        raise ValueError(f"{sf.code}: Goldbox listing missing (blocked or changed page)")

    parsed: list[ScrapedProduct] = []
    raw_ids: set[str] = set()
    for item in products:
        if not isinstance(item, dict) or not item.get("asin"):
            continue
        product_id = str(item["asin"])
        raw_ids.add(product_id)
        price = item.get("price") or {}
        sale = _embedded_amount((price.get("priceToPay") or {}).get("price"))
        original = _embedded_amount((price.get("basisPrice") or {}).get("price"))
        prices = discount_prices(sale, original)
        name = item.get("title")
        product_url = absolute_url(item.get("link"), sf.base_url)
        if not prices or not name or not product_url:
            continue

        sale, original, pct = prices
        image = item.get("image") or {}
        image_url = image.get("hiRes", {}).get("baseUrl") or image.get("lowRes", {}).get("baseUrl")
        parsed.append(ScrapedProduct(
            product_id=product_id,
            storefront=sf.code,
            name=str(name)[:200],
            url=product_url,
            image_url=absolute_url(image_url, sf.base_url),
            price=sale,
            original_price=original,
            discount_pct=pct,
            currency=sf.currency,
        ))
    return ListingPage(parsed, raw_ids)


def _balanced_json(text: str, start: int) -> str:
    """Return the object beginning at or after ``start`` in JavaScript text."""
    while start < len(text) and text[start].isspace():
        start += 1
    if start >= len(text) or text[start] != "{":
        raise ValueError("embedded Amazon payload is not an object")

    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    raise ValueError("unterminated Amazon payload")


def _embedded_amount(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None

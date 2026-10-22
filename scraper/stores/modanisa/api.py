"""Read Modanisa's visible listing prices, excluding conditional coupons."""

import re
from typing import Optional
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct
from .._http import ListingPage, absolute_url, discount_prices
from .storefronts import ModanisaStorefront

_COUNTRY = re.compile(r"\bvar\s+shipmentCountryId\s*=\s*['\"](\d+)['\"]")


def _price(node, currency: str) -> Optional[float]:
    if node is None:
        return None
    text = node.get_text(" ", strip=True).replace("\xa0", " ")
    if currency == "TRY":
        match = re.fullmatch(r"([\d.,]+)\s*TL", text)
        value = match[1].replace(".", "").replace(",", ".") if match else ""
    else:
        match = re.fullmatch(r"\$\s*([\d.,]+)", text)
        value = match[1].replace(",", "") if match else ""
    try:
        return float(value)
    except ValueError:
        return None


def parse_listing(html: str, sf: ModanisaStorefront, url: str) -> ListingPage:
    country = _COUNTRY.search(html)
    if not country or country[1] != sf.country_id:
        raise ValueError(f"{sf.code}: shipping country was not applied")
    soup = BeautifulSoup(html, "lxml")
    if soup.select_one('[data-testid="listing-main"]') is None:
        raise ValueError(f"{sf.code}: listing missing (blocked or changed page)")
    products = []
    raw_ids = set()
    for card in soup.select('[data-testid="listing-product"]'):
        if card.get("data-product-display-currency") != sf.price_currency:
            raise ValueError(f"{sf.code}: unexpected product currency")
        pid = card.get("data-product-id")
        if not pid:
            continue
        raw_ids.add(pid)
        original_node = card.select_one(
            '[data-testid="listing-product-primary-price"].l-line-through',
        )
        sale_node = card.select_one('[data-testid="listing-product-price"]')
        if sale_node is None:
            sale_node = card.select_one('[data-testid="listing-product-secondary-price"]')
        prices = discount_prices(_price(sale_node, sf.price_currency),
                                 _price(original_node, sf.price_currency))
        name_node = card.select_one('[data-testid="listing-product-name"]')
        link = card.select_one('a[data-testid="listing-product-link"][href]')
        product_url = absolute_url(link.get("href") if link else None, sf.base_url)
        name = name_node.get_text(" ", strip=True) if name_node else ""
        if not prices or not name or not product_url:
            continue
        price, original, pct = prices
        image = card.select_one('[data-testid="listing-product-image"]')
        products.append(ScrapedProduct(
            product_id=pid, storefront=sf.code, name=name[:200], url=product_url,
            brand=card.get("data-product-brand") or None,
            image_url=absolute_url(image.get("src") if image else None, sf.base_url),
            price=price, original_price=original, discount_pct=pct,
            currency=sf.currency, is_outlet=True,
        ))

    current = int(parse_qs(urlsplit(url).query).get("page", ["1"])[0])
    next_url = None
    for link in soup.select('[data-testid="listing-pagination"] a[href]'):
        query = parse_qs(urlsplit(link["href"]).query)
        if query.get("page") == [str(current + 1)]:
            next_url = link["href"]
            break
    return ListingPage(products, raw_ids, next_url)

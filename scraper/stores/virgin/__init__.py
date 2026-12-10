"""Virgin Megastore UAE clearance with live product availability."""

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPStorefront, absolute_url, discount_prices
from .._http.detail import DetailEnrichedHTTPStore, DetailListingPage, ListingProductRef
from .._http.jsonld import structured_objects


_PRODUCT_PATH = re.compile(r"/p/([0-9]+)/?$")
_AMOUNT = re.compile(r"\bAED\s+(\d[\d,]*(?:\.\d+)?)")


class VirginStore(DetailEnrichedHTTPStore):
    code = "virgin"
    display_name = "Virgin Megastore"
    detail_limit = 12
    _storefronts = (HTTPStorefront(
        code="virgin_uae", display_name="Virgin Megastore UAE", currency="AED",
        store_code=code, base_url="https://app.virginmegastore.ae",
        listings=(("Clearance", "/en/selection/clearance-limited-time-deals/c/n990400"),),
    ),)

    def parse_listing(self, html, sf, url):
        soup = BeautifulSoup(html, "lxml")
        market = soup.select_one("main[data-currency-iso-code]")
        if not market or market["data-currency-iso-code"] != sf.currency:
            raise ValueError(f"{sf.code}: unexpected storefront currency")
        refs = {}
        cards = soup.select("li.product-list__item")
        if not cards:
            raise ValueError(f"{sf.code}: clearance page did not contain product cards")
        for card in cards:
            link = card.select_one("a.product-list__name[href]")
            if not link or not card.select_one(".price__value--original"):
                continue
            item_url = absolute_url(link["href"], sf.base_url)
            target = urlsplit(item_url or "")
            sku = _PRODUCT_PATH.search(target.path)
            if target.hostname == urlsplit(sf.base_url).hostname and sku:
                refs[sku[1]] = ListingProductRef(sku[1], link.get_text(" ", strip=True), item_url)
        next_link = soup.select_one('a[rel="next"][href]')
        next_url = absolute_url(next_link["href"], url) if next_link else None
        return DetailListingPage(list(refs.values()), next_url)

    def parse_detail(self, html, sf, ref):
        soup = BeautifulSoup(html, "lxml")
        item = next(structured_objects(soup, "Product"), None)
        if not item or str(item.get("sku")) != ref.product_id or not item.get("name"):
            raise ValueError(f"{sf.code}: product data did not match the listed SKU")
        offer = item.get("offers")
        if not isinstance(offer, dict):
            raise ValueError(f"{sf.code}: missing product offer")
        price = offer.get("priceSpecification")
        if not isinstance(price, dict) or price.get("priceCurrency") != sf.currency:
            raise ValueError(f"{sf.code}: unexpected offer currency")
        if str(offer.get("availability", "")).rsplit("/", 1)[-1] != "InStock":
            return None
        original = soup.select_one(".productDetail .price__value--original")
        matched = _AMOUNT.search(original.get_text(" ", strip=True)) if original else None
        discount = discount_prices(price.get("price"), matched[1].replace(",", "") if matched else None)
        if discount is None:
            return None
        sale, was, percent = discount
        image = item.get("image")
        return ScrapedProduct(
            product_id=ref.product_id, storefront=sf.code, name=item["name"], url=ref.url,
            image_url=absolute_url(image[0] if isinstance(image, list) and image else image, sf.base_url),
            price=sale, original_price=was, discount_pct=percent, currency=sf.currency,
        )


store = VirginStore()

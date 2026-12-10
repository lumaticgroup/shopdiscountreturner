"""Nike UAE sale and stock-checked product pages."""

import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPStorefront, absolute_url, discount_prices
from .._http.detail import DetailEnrichedHTTPStore, DetailListingPage, ListingProductRef
from .._http.jsonld import structured_objects


_REFERENCE_PRICE = re.compile(r"\bAED\s+(\d[\d,]*(?:\.\d+)?)")


class NikeStore(DetailEnrichedHTTPStore):
    code = "nike"
    display_name = "Nike"
    _storefronts = (HTTPStorefront(
        code="nike_uae", display_name="Nike UAE", currency="AED",
        store_code=code, base_url="https://www.nike.ae", listings=(("Sale", "/sale"),),
    ),)

    def parse_listing(self, html, sf, url):
        soup = BeautifulSoup(html, "lxml")
        refs = {}
        for block in structured_objects(soup, "ItemList"):
            for item in block.get("itemListElement") or []:
                if not isinstance(item, dict):
                    continue
                link = absolute_url(item.get("url"), sf.base_url)
                if not link:
                    continue
                target = urlsplit(link)
                if target.hostname != urlsplit(sf.base_url).hostname or not target.path.endswith(".html"):
                    continue
                sku = PurePosixPath(target.path).stem
                refs[sku] = ListingProductRef(sku, "", target._replace(query="", fragment="").geturl())
        if not refs:
            raise ValueError(f"{sf.code}: sale page did not contain product links")
        return DetailListingPage(list(refs.values()))

    def parse_detail(self, html, sf, ref):
        soup = BeautifulSoup(html, "lxml")
        item = next(structured_objects(soup, "Product"), None)
        if not item or item.get("sku") != ref.product_id or not item.get("name"):
            raise ValueError(f"{sf.code}: product data did not match the listed SKU")
        offer = item.get("offers")
        if not isinstance(offer, dict) or offer.get("priceCurrency") != sf.currency:
            raise ValueError(f"{sf.code}: unexpected offer currency")
        if str(offer.get("availability", "")).rsplit("/", 1)[-1] != "InStock":
            return None
        original = soup.select_one(".b-pdp__priceline .js-price__sale del")
        matched = _REFERENCE_PRICE.search(original.get_text(" ", strip=True)) if original else None
        price = discount_prices(offer.get("price"), matched[1].replace(",", "") if matched else None)
        if price is None:
            return None
        sale, was, percent = price
        brand = item.get("brand")
        image = item.get("image")
        return ScrapedProduct(
            product_id=ref.product_id, storefront=sf.code, name=item["name"], url=ref.url,
            brand=brand.get("name") if isinstance(brand, dict) else None,
            image_url=absolute_url(image[0] if isinstance(image, list) and image else image, sf.base_url),
            price=sale, original_price=was, discount_pct=percent, currency=sf.currency,
        )


store = NikeStore()

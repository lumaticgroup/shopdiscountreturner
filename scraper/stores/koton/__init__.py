"""Koton Turkey product cards expose SKU-level stock and unconditional prices."""

import json
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct
from .._http import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices


class KotonStore(HTTPListingStore):
    code = "koton"
    display_name = "Koton"
    _departments = (("Kadın", "/kadin-giyim/"), ("Erkek", "/erkek-giyim/"),
                    ("Kız Çocuk", "/cocuk-kiz-cocuk/"), ("Erkek Çocuk", "/cocuk-erkek-cocuk/"),
                    ("Kız Bebek", "/bebek-kiz-bebek/"), ("Erkek Bebek", "/bebek-erkek-bebek/"))
    _market = HTTPStorefront(
        code="koton_tr", display_name="Koton Turkey", store_code=code, currency="TRY",
        base_url="https://www.koton.com",
        listings=_departments + tuple((name, path + "?sorter=price") for name, path in _departments),
    )

    @property
    def storefronts(self):
        return [self._market]

    def parse_page(self, html, sf, url):
        soup = BeautifulSoup(html, "lxml")
        products, raw_ids, categories = [], set(), {}
        for card in soup.select(".js-product-wrapper[data-sku]"):
            payload = card.select_one(".js-insider-product")
            if payload is None:
                continue
            try:
                item = json.loads(payload.get_text())
            except ValueError:
                continue
            sku = card["data-sku"]
            if not isinstance(item, dict) or not sku or str(item.get("id")) != sku:
                continue
            if item.get("currency") != sf.currency:
                raise ValueError(f"{sf.code}: unexpected product currency")
            sale, regular = item.get("unit_sale_price"), item.get("unit_price")
            if not all(type(amount) in (float, int) and amount > 0 for amount in (sale, regular)):
                continue
            raw_ids.add(sku)
            prices = discount_prices(sale, regular)
            if not prices or type(item.get("stock")) is not int or item["stock"] < 1:
                continue
            link = absolute_url(item.get("url"), sf.base_url)
            if not link or link != urljoin(sf.base_url, card.get("data-url", "")) or urlsplit(link).netloc != "www.koton.com":
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            price, original, percent = prices
            products.append(ScrapedProduct(product_id=sku, storefront=sf.code, name=name[:200], brand="Koton",
                                           url=link, price=price, original_price=original, discount_pct=percent,
                                           currency=sf.currency, image_url=absolute_url(item.get("product_image_url"), sf.base_url)))
            taxonomy = item.get("taxonomy")
            if isinstance(taxonomy, list) and taxonomy and isinstance(taxonomy[-1], str):
                categories[sku] = taxonomy[-1]
        if not raw_ids:
            raise ValueError(f"{sf.code}: no readable SKU and price records")
        next_link = soup.select_one('link[rel~="next"][href]')
        next_url = urljoin(url, next_link["href"]) if next_link else None
        if next_url and urlsplit(next_url).path != urlsplit(url).path:
            next_url = None
        # Koton drops the sort order from its next link. Sample two low-price
        # pages per department in addition to the regular recommendations.
        query = parse_qs(urlsplit(url).query)
        if next_url and query.get("sorter") == ["price"]:
            page = parse_qs(urlsplit(next_url).query).get("page")
            next_url = url.split("?")[0] + "?sorter=price&page=2" if page == ["2"] else None
        return ListingPage(products, raw_ids, next_url, categories)


store = KotonStore()

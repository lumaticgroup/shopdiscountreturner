"""Faces UAE sale offers with a single price and confirmed availability."""

import json
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPListingStore, HTTPStorefront, ListingPage, absolute_url, discount_prices


class FacesStore(HTTPListingStore):
    code = "faces"
    display_name = "Faces"
    _storefronts = (HTTPStorefront(
        code="faces_uae", display_name="Faces UAE", currency="AED", store_code=code,
        base_url="https://www.faces.ae", listings=(("Sale", "/en/sale"),),
    ),)

    @property
    def storefronts(self):
        return list(self._storefronts)

    def parse_page(self, html, sf, url):
        soup = BeautifulSoup(html, "lxml")
        cards = soup.select(".js-product-tile[data-sku]")
        if not cards:
            raise ValueError(f"{sf.code}: sale page did not contain product cards")
        products, raw_ids = [], set()
        for card in cards:
            sku = card["data-sku"]
            raw_ids.add(sku)
            single_offer = card.select_one('.product-tile-pricing [itemtype="http://schema.org/Offer"]')
            if not single_offer:
                continue
            now = single_offer.select_one(".sales [content]")
            before = single_offer.select_one(".strike-through [content]")
            currency = single_offer.select_one('[itemprop="priceCurrency"][content]')
            if not now or not before or not currency or currency["content"] != sf.currency:
                continue
            try:
                listing = json.loads(card.get("data-gtm-enhancedecommerce-impression", "[]"))
            except ValueError:
                continue
            identifiers = {sku, card.get("data-ean")} - {None, ""}
            inventory = next((item for item in listing if item.get("item_variant") in identifiers
                              and item.get("currency") == sf.currency), None)
            if not inventory or inventory.get("item_in_stock") is not True:
                continue
            prices = discount_prices(now["content"], before["content"])
            anchor = card.select_one(".product-tile-name-link[href]")
            product_url = absolute_url(anchor["href"], sf.base_url) if anchor else None
            if not prices or not product_url or urlsplit(product_url).hostname != urlsplit(sf.base_url).hostname:
                continue
            sale, original, percent = prices
            image = card.select_one("img.tile-image")
            name = anchor.get_text(" ", strip=True)
            if name:
                products.append(ScrapedProduct(
                    product_id=sku, storefront=sf.code, name=name[:200], url=product_url,
                    brand=inventory.get("item_brand"), price=sale, original_price=original, discount_pct=percent,
                    currency=sf.currency, image_url=absolute_url(image.get("src") if image else None, sf.base_url),
                ))
        return ListingPage(products, raw_ids)


store = FacesStore()

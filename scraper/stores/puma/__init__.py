"""PUMA UAE sale listings with stock checks for the selected colour."""

from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPStorefront, absolute_url, discount_prices
from .._http.detail import DetailEnrichedHTTPStore, DetailListingPage, ListingProductRef
from .._http.jsonld import structured_objects


class PumaStore(DetailEnrichedHTTPStore):
    code = "puma"
    display_name = "PUMA"
    detail_limit = 16
    _storefronts = (HTTPStorefront(
        code="puma_uae", display_name="PUMA UAE", currency="AED", store_code=code,
        base_url="https://ae.puma.com", listings=(("Sale", "/ae/en/sale"),),
    ),)

    def parse_listing(self, html, sf, url):
        soup = BeautifulSoup(html, "lxml")
        blocks = list(structured_objects(soup, "ItemList"))
        cards = soup.select('a.product-tile[data-testid^="sf-product-tile-"][href]')
        if not blocks or not cards:
            raise ValueError(f"{sf.code}: sale page did not contain product cards")
        offers = {}
        for block in blocks:
            for entry in block.get("itemListElement", []):
                item = entry.get("item", {})
                offer = item.get("offers")
                if isinstance(offer, dict) and offer.get("priceCurrency") == sf.currency:
                    offers[item.get("url")] = offer.get("price")
        if not offers:
            raise ValueError(f"{sf.code}: missing offers in storefront currency")

        refs = []
        for card in cards:
            link = absolute_url(card["href"], sf.base_url)
            if not link or urlsplit(link).hostname != urlsplit(sf.base_url).hostname:
                continue
            if offers.get(link) is None or not _original_price(card):
                continue
            sku = card["data-testid"].removeprefix("sf-product-tile-")
            refs.append(ListingProductRef(sku, "", link))
        next_link = soup.select_one('a[aria-label="Next page"][href]')
        next_url = absolute_url(next_link["href"], url) if next_link else None
        return DetailListingPage(refs, next_url)

    def parse_detail(self, html, sf, ref):
        soup = BeautifulSoup(html, "lxml")
        item = next(structured_objects(soup, "Product"), None)
        if not item or item.get("sku") != ref.product_id or not item.get("name"):
            raise ValueError(f"{sf.code}: unexpected product SKU")
        offer = item.get("offers")
        if not isinstance(offer, dict) or offer.get("priceCurrency") != sf.currency:
            raise ValueError(f"{sf.code}: unexpected offer currency")
        if str(offer.get("availability", "")).rsplit("/", 1)[-1] != "InStock":
            return None
        prices = discount_prices(offer.get("price"), _original_price(soup))
        if not prices:
            return None
        sale, original, percent = prices
        image = item.get("image")
        return ScrapedProduct(
            product_id=ref.product_id, storefront=sf.code, name=item["name"], url=ref.url,
            brand="PUMA", price=sale, original_price=original, discount_pct=percent,
            currency=sf.currency,
            image_url=absolute_url(image[0] if isinstance(image, list) and image else image, sf.base_url),
        )


def _original_price(node):
    price = node.select_one('s[aria-label^="original price"]')
    return price.get_text(strip=True).replace(",", "") if price else None


store = PumaStore()

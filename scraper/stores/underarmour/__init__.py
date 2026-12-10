"""Under Armour public sale grids and stock-checked product detail."""

from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct

from .._http import HTTPStorefront, absolute_url, discount_prices
from .._http.detail import DetailEnrichedHTTPStore, DetailListingPage, ListingProductRef
from .._http.jsonld import structured_objects


class UnderArmourStore(DetailEnrichedHTTPStore):
    code = "underarmour"
    display_name = "Under Armour"
    _storefronts = (
        HTTPStorefront(
            code="underarmour_uae", display_name="Under Armour UAE", currency="AED", store_code=code,
            base_url="https://www.underarmour.ae", listings=(("Sale", "/en/sale"),),
        ),
        HTTPStorefront(
            code="underarmour_sa", display_name="Under Armour Saudi Arabia", currency="SAR", store_code=code,
            base_url="https://www.underarmour.sa", listings=(("Sale", "/en/sale"),),
        ),
    )

    def parse_listing(self, html, sf, url):
        soup = BeautifulSoup(html, "lxml")
        cards = soup.select(".js-product-tile[data-pid]")
        if not cards:
            raise ValueError(f"{sf.code}: sale grid did not contain product cards")
        products = []
        for card in cards:
            anchor = card.select_one("a.product__name-link[href]")
            link = absolute_url(anchor["href"], sf.base_url) if anchor else None
            if not link or urlsplit(link).hostname != urlsplit(sf.base_url).hostname or not _original_price(card):
                continue
            products.append(ListingProductRef(card["data-pid"], "", link))
        # The Saudi grid works on its public sale page. Requests for products
        # from the AJAX continuation timed out in the live scrape.
        more = soup.select_one(".js-show-more-btn[data-url]") if sf.code == "underarmour_uae" else None
        next_page = absolute_url(more["data-url"], url) if more else None
        return DetailListingPage(products, next_page)

    def parse_detail(self, html, sf, ref):
        soup = BeautifulSoup(html, "lxml")
        data = next(structured_objects(soup, "Product"), None)
        if not data or data.get("sku") != ref.product_id or not data.get("name"):
            raise ValueError(f"{sf.code}: unexpected product SKU")
        offer = data.get("offers")
        if not isinstance(offer, dict) or offer.get("priceCurrency") != sf.currency:
            raise ValueError(f"{sf.code}: unexpected offer currency")
        if str(offer.get("availability", "")).rsplit("/", 1)[-1] != "InStock":
            return None
        prices = discount_prices(offer.get("price"), _original_price(soup))
        if not prices:
            return None
        sale, original, percent = prices
        image = data.get("image")
        return ScrapedProduct(
            product_id=ref.product_id, storefront=sf.code, name=data["name"][:200], url=ref.url,
            brand="Under Armour", price=sale, original_price=original, discount_pct=percent,
            currency=sf.currency,
            image_url=absolute_url(image[0] if isinstance(image, list) and image else image, sf.base_url),
        )


def _original_price(node):
    price = node.select_one(".strike-through.list .value[content]")
    return price["content"] if price else None


store = UnderArmourStore()

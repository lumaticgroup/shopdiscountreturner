"""Read Level Shoes' public Next.js/Apollo listing, with actual price checks.

The /women/sale path currently falls back to the ordinary women's catalog.
Use real category links and compare numeric prices; a sale URL or badge alone
does not make a product discounted.
"""

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from scraper.models import ScrapedProduct
from .._http import HTTPStorefront, ListingPage, absolute_url, discount_prices


def parse_listing(html: str, sf: HTTPStorefront, url: str) -> ListingPage:
    script = BeautifulSoup(html, "lxml").find("script", id="__NEXT_DATA__")
    if script is None:
        raise ValueError(f"{sf.code}: listing state missing (blocked or changed page)")
    props = json.loads(script.get_text()).get("props", {}).get("pageProps", {})
    root = props.get("__APOLLO_STATE__", {}).get("ROOT_QUERY", {})
    listing = next((v for k, v in root.items() if k.startswith("_productList:")), None)
    if not isinstance(listing, dict) or not isinstance(listing.get("products"), list):
        raise ValueError(f"{sf.code}: product listing missing")
    if props.get("countryCode") != "ae" or listing.get("currency") != sf.currency:
        raise ValueError(f"{sf.code}: unexpected country or currency")

    items = listing["products"]
    raw_ids = set()
    products = []
    for item in items:
        if not isinstance(item, dict) or item.get("id") is None:
            continue
        pid = str(item["id"])
        raw_ids.add(pid)
        prices = discount_prices(item.get("rawSalePrice"), item.get("rawOriginalPrice"))
        product_url = absolute_url((item.get("action") or {}).get("url"), sf.base_url)
        name = item.get("name")
        if (not prices or not name or not product_url or not item.get("isInStock")
                or item.get("isNonPurchasable")):
            continue
        price, original, pct = prices
        products.append(ScrapedProduct(
            product_id=pid, storefront=sf.code, name=str(name)[:200], url=product_url,
            brand=item.get("brandName"),
            image_url=absolute_url((item.get("image") or {}).get("url"), sf.base_url),
            price=price, original_price=original, discount_pct=pct, currency=sf.currency,
        ))

    # SSR accumulates pages: ?page=1 contains the first 96 products (48 per
    # page). The response's pagination.page stays 0, so advance the URL's
    # page parameter. The shared scraper ignores previously seen IDs.
    next_url = None
    total = (listing.get("pagination") or {}).get("totalCount", 0)
    if items and len(items) < int(total):
        parsed = urlsplit(url)
        query = dict(parse_qsl(parsed.query))
        query["page"] = str(int(query.get("page", "0")) + 1)
        next_url = urlunsplit(parsed._replace(query=urlencode(query)))
    return ListingPage(products, raw_ids, next_url)

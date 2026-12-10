import json

import pytest

import config
from scraper.stores.decathlon import store as decathlon
from scraper.stores.nike import store as nike
from scraper.stores.virgin import store as virgin


NIKE_LISTING = """
<script type="application/ld+json">
{"@type":"ItemList","itemListElement":[{"url":"/en/example-shoes/NK123.html"}]}
</script>
"""
NIKE_DETAIL = """
<script type="application/ld+json">
{"@type":"Product","sku":"NK123","name":"Example Shoes",
"offers":{"price":"60","priceCurrency":"AED","availability":"https://schema.org/InStock"}}
</script>
<div class="b-pdp__priceline"><div class="js-price__sale"><del>AED 100</del></div></div>
"""
VIRGIN_LISTING = """
<main data-currency-iso-code="AED">
  <ul><li class="product-list__item">
    <a class="product-list__name" href="/en/example/p/123">Example Item</a>
    <span class="price__value--original">AED 100</span>
  </li></ul>
</main>
"""
VIRGIN_DETAIL = """
<script type="application/ld+json">
{"@type":"Product","sku":"123","name":"Example Item",
"offers":{"priceSpecification":{"price":60,"priceCurrency":"AED"},
"availability":"http://schema.org/InStock"}}
</script>
<div class="productDetail"><span class="price__value--original">AED 100</span></div>
"""


@pytest.mark.parametrize("store, listing, detail", [
    (nike, NIKE_LISTING, NIKE_DETAIL),
    (virgin, VIRGIN_LISTING, VIRGIN_DETAIL),
])
def test_uae_product_offer_requires_live_stock_and_uses_configured_floor(store, listing, detail, monkeypatch):
    storefront, = store.storefronts
    ref, = store.parse_listing(listing, storefront, storefront.base_url).products

    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 40)
    product = store.parse_detail(detail, storefront, ref)
    assert (product.price, product.original_price, product.discount_pct, product.currency) == (60, 100, 40, "AED")
    assert store.parse_detail(detail.replace("InStock", "OutOfStock"), storefront, ref) is None
    with pytest.raises(ValueError, match="currency"):
        store.parse_detail(detail.replace('"AED"', '"USD"'), storefront, ref)
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 41)
    assert store.parse_detail(detail, storefront, ref) is None


def test_decathlon_uses_stock_and_compare_price_of_linked_variant(monkeypatch):
    storefront, = decathlon.storefronts
    url = storefront.base_url + storefront.listings[0][1]
    selected = {"id": 101, "available": True, "price": "35.00", "compare_at_price": "69.00"}
    alternate = {"id": 102, "available": False, "price": "15.00", "compare_at_price": "40.00"}
    data = {"products": [{"id": 99, "title": "Example", "handle": "example", "variants": [alternate, selected]}]}
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 40)
    page = decathlon.parse_page(json.dumps(data), storefront, url)
    product, = page.products
    assert page.raw_ids == {"101", "102"}
    assert product.url == f"{storefront.base_url}/products/example?variant=101"
    assert (product.product_id, product.price, product.original_price, product.currency) == ("101", 35, 69, "AED")
    selected["available"] = False
    assert not decathlon.parse_page(json.dumps(data), storefront, url).products

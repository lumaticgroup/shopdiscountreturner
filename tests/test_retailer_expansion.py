import json

import pytest

import config
from scraper.stores import STOREFRONTS, store_for_storefront
from scraper.stores._http.detail import ListingProductRef


@pytest.fixture(autouse=True)
def discount_floor(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 40)


@pytest.mark.parametrize("code", ["elctoys_uae", "clearance_uae", "jashanmal_uae"])
def test_shopify_feed_requires_stock_and_links_the_priced_variant(code):
    sf = STOREFRONTS[code]
    store = store_for_storefront(code)
    payload = {"products": [{
        "id": 99, "handle": "toy", "title": "Toy", "variants": [
            {"id": 101, "available": False, "price": "10.00", "compare_at_price": "100.00"},
            {"id": 102, "available": True, "price": "45.50", "compare_at_price": "90.00"},
            {"id": 103, "available": True, "price": "20.00", "compare_at_price": None},
        ],
    }]}
    result = store.parse_page(json.dumps(payload), sf, sf.base_url + sf.listings[0][1])
    product, = result.products
    assert (product.product_id, product.price, product.original_price, product.currency) == ("99", 45.5, 90, "AED")
    assert product.url == sf.base_url + "/products/toy?variant=102"


def test_toy_corner_requires_an_active_sale_and_scales_minor_units():
    sf = STOREFRONTS["toycorner_uae"]
    store = store_for_storefront(sf.code)
    item = {"id": 11, "name": "Arts &amp; Crafts", "permalink": sf.base_url + "/product/example/",
            "type": "simple", "on_sale": True, "is_in_stock": True, "is_purchasable": True,
            "prices": {"currency_code": "AED", "currency_minor_unit": 2, "price": "4530",
                       "sale_price": "4530", "regular_price": "9000"}}
    ended = {**item, "id": 12, "prices": {**item["prices"], "price": "9000"}}
    unavailable = {**item, "id": 13, "is_in_stock": False}
    result = store.parse_page(json.dumps([item, ended, unavailable]), sf, sf.base_url)
    product, = result.products
    assert (product.name, product.price, product.original_price, product.currency) == ("Arts & Crafts", 45.30, 90, "AED")


def test_puma_detail_requires_the_same_colour_and_live_stock():
    sf = STOREFRONTS["puma_uae"]
    store = store_for_storefront(sf.code)
    ref = ListingProductRef("123456_02", "", sf.base_url + "/ae/en/pd/example/123456.html?color=02")
    html = """
    <script type="application/ld+json">
      {"@type":"Product","sku":"123456_02","name":"Shoe",
       "offers":{"priceCurrency":"AED","price":60,"availability":"https://schema.org/InStock"}}
    </script><s aria-label="original price Dh 100">100</s>
    """
    assert store.parse_detail(html, sf, ref).discount_pct == 40
    assert store.parse_detail(html.replace("InStock", "OutOfStock"), sf, ref) is None
    with pytest.raises(ValueError, match="SKU"):
        store.parse_detail(html.replace("123456_02", "123456_03"), sf, ref)


def test_mumzworld_requires_the_uae_market_and_single_stocked_item():
    sf = STOREFRONTS["mumzworld_uae"]
    store = store_for_storefront(sf.code)
    item = {"id": 101, "name": "Toy", "url_key": "toy", "type_id": "simple", "stock_status": "IN_STOCK",
            "price_range": {"minimum_price": {"final_price": {"value": 60, "currency": "AED"},
                                              "regular_price": {"value": 100, "currency": "AED"}}}}
    items = [item, {**item, "id": 102, "type_id": "configurable"},
             {**item, "id": 103, "stock_status": "OUT_OF_STOCK"}]
    page = {"products": {"page_info": {"total_pages": 1}, "items": items}}
    query = {"queryKey": ["categoryProducts", {"countryCode": "AE"}],
             "state": {"data": {"pages": [page]}}}
    flight = "10:" + json.dumps(["$", "$L49", None, {"state": {"queries": [query]}}])
    html = f"<script>self.__next_f.push({json.dumps([1, flight])})</script>"
    result = store.parse_page(html, sf, sf.base_url)
    product, = result.products
    assert (product.url, product.discount_pct) == (sf.base_url + "/en/toy", 40)


def test_faces_matches_stock_by_ean_when_ean_differs_from_sku():
    sf = STOREFRONTS["faces_uae"]
    store = store_for_storefront(sf.code)
    html = """
    <div class="js-product-tile" data-sku="123" data-ean="456"
         data-gtm-enhancedecommerce-impression='[{"item_variant":"456","item_in_stock":true,"currency":"AED"}]'>
      <a class="product-tile-name-link" href="/en/p/item-123.html">Item</a>
      <div class="product-tile-pricing">
        <span itemtype="http://schema.org/Offer">
          <meta itemprop="priceCurrency" content="AED"/>
          <span class="sales"><span content="60"></span></span>
          <span class="strike-through"><span content="100"></span></span>
        </span>
      </div>
    </div>
    """
    product, = store.parse_page(html, sf, sf.base_url).products
    assert (product.product_id, product.discount_pct) == ("123", 40)
    assert not store.parse_page(html.replace('"item_in_stock":true', '"item_in_stock":false'), sf, sf.base_url).products


def test_squatwolf_uses_stocked_aed_size_and_rejects_ambiguous_reference():
    sf = STOREFRONTS["squatwolf_uae"]
    store = store_for_storefront(sf.code)
    reference = {"amount": "100", "currencyCode": "AED"}
    item = {"id": "gid://shopify/Product/99", "handle": "tee", "title": "Tee", "availableForSale": True,
            "compareAtPriceRange": {"minVariantPrice": reference, "maxVariantPrice": reference},
            "variants": [
                {"id": "gid://shopify/ProductVariant/1", "availableForSale": False,
                 "price": {"amount": "20", "currencyCode": "AED"}},
                {"id": "gid://shopify/ProductVariant/2", "availableForSale": True,
                 "price": {"amount": "55", "currencyCode": "AED"}},
            ]}

    def page():
        listing = json.dumps({"products": [item]}, separators=(",", ":"))
        html = f"<script>self.__next_f.push({json.dumps([1, listing])})</script>"
        return store.parse_page(html, sf, sf.base_url)

    product, = page().products
    assert (product.price, product.discount_pct) == (55, 45)
    assert product.url.endswith("/en-ae/products/tee?variant=2")
    item["compareAtPriceRange"]["maxVariantPrice"] = {**reference, "amount": "120"}
    assert not page().products


@pytest.mark.parametrize("code, currency", [("underarmour_uae", "AED"), ("underarmour_sa", "SAR")])
def test_under_armour_requires_stock_and_both_prices(code, currency):
    sf = STOREFRONTS[code]
    store = store_for_storefront(sf.code)
    ref = ListingProductRef("UA-1", "", sf.base_url + "/en/UA-1.html")
    html = """
    <script type="application/ld+json">
    {"@type":"Product","sku":"UA-1","name":"Hat",
     "offers":{"priceCurrency":"AED","price":60,"availability":"http://schema.org/InStock"}}
    </script>
    <span class="strike-through list"><span class="value" content="100">AED 100</span></span>
    """.replace("AED", currency)
    assert store.parse_detail(html, sf, ref).discount_pct == 40
    assert store.parse_detail(html.replace("InStock", "OutOfStock"), sf, ref) is None
    assert store.parse_detail(html.replace('class="strike-through list"', ""), sf, ref) is None
    with pytest.raises(ValueError, match="currency"):
        store.parse_detail(html.replace(currency, "USD"), sf, ref)

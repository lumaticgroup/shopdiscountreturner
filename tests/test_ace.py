import json

import config
from scraper.stores.ace import MARKER, in_stock, parse_listing


def listing():
    row = {"productID": "2321556", "ProductTitle": {"EN": "Bali set"},
           "c_category_lvl1": {"EN": "Outdoor Living"}, "productSalePrice": 1249, "productPrice": 2499}
    data = {"ace_prod_product_ae": {"results": [{"hits": [row]}]}}
    return (f'<script>{MARKER} = {json.dumps(data)};</script>'
            '<a href="/en/products/bali-set/2321556">Bali</a>')


def test_ace_threshold_preserves_category(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 51)
    items = parse_listing(listing())
    assert items["2321556"] == ("Outdoor Living", None)


def test_ace_checks_variant_prices_and_stock(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    product = parse_listing(listing())["2321556"][1]
    html = """<script type="application/ld+json">{"@type":"Product","sku":"2321556",
    "offers":{"priceCurrency":"AED","price":"1249.00","availability":"https://schema.org/InStock"}}
    </script><span class="ProductTitlePrice_productSalePrice__abc">AED 2,499.00</span>"""
    assert in_stock(html, product)
    for value, replacement in [("InStock", "OutOfStock"), ("1249", "1499"), ("2,499", "2,999"), ("AED", "USD")]:
        assert not in_stock(html.replace(value, replacement), product)

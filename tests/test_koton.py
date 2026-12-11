import json

import pytest

import config
from scraper.stores.koton import store


def test_koton_qualifies_by_price_on_the_same_stocked_variant(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    sf, = store.storefronts
    item = dict(id="8681", name="Elbise", currency="TRY", url=sf.base_url + "/elbise/",
                unit_sale_price=65, unit_price=100, stock=1, taxonomy=["WOMEN", "DRESSES"])

    def read(**changes):
        html = ('<div class="js-product-wrapper" data-sku="8681" data-url="/elbise/">'
                '<div class="js-insider-product">' + json.dumps(dict(item, **changes))
                + '</div>Sepette %50</div><link rel="next" href="?page=2">')
        return store.parse_page(html, sf, sf.base_url + "/kadin-giyim/")

    page = read()
    assert page.products[0].discount_pct == 35 and page.category_names == {"8681": "DRESSES"}
    assert page.next_url == sf.base_url + "/kadin-giyim/?page=2"
    assert read(unit_sale_price=100).raw_ids == {"8681"}
    assert not read(unit_sale_price=100).products
    assert not read(stock=0).products
    assert not read(url="https://example.com/elbise/").products
    with pytest.raises(ValueError):
        read(currency="EUR")
    with pytest.raises(ValueError):
        read(id="8682")

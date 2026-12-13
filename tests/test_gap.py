import config
from scraper.stores.gap import parse_page

CARD = """
<div class="js-product-tile" data-pid="910093000"
 data-gtm-enhancedecommerce-impression='[{"item_id":"910093000","item_variant":"910093000",
 "currency":"AED","item_in_stock":true,"item_category":"girls","item_name":"Jacket","price":429,"discount":171.6}]'>
 <a itemprop="url" href="/en/kids-jacket/910093000.html"></a>
 <meta itemprop="priceCurrency" content="AED">
 <span class="old-price"><span itemprop="price" content="429.00"></span></span>
 <span class="current-price"><span itemprop="price" content="257.40"></span></span>
</div>
"""


def test_gap_checks_stock_and_prices_for_same_colour(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 40)
    items, more = parse_page(CARD + '<button class="js-show-more" data-url="/next"></button>')
    category, product = items["910093000"]
    assert more and category == "Girls" and product.discount_pct == 40
    assert parse_page(CARD.replace("girls", "hidden-categories"))[0]["910093000"][0] == "Other"
    assert product.price == 257.4 and product.original_price == 429
    for old, new in [("true", "false"), ("257.40", "199"), ("171.6", "99"), ('content="AED"', 'content="SAR"')]:
        assert parse_page(CARD.replace(old, new))[0]["910093000"] == ("Girls", None)
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 41)
    assert parse_page(CARD)[0]["910093000"] == ("Girls", None)

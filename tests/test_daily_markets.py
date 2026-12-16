import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

import config
import db
from scraper import get_storefront
from scraper.stores._http.market_deals import SOURCES, parse
from scraper.stores.modanisa.sitemap import parse as detail
from scraper.stores.notino import CAP
from scraper.stores.shein import store


def test_daily_actor_caps():
    assert (Decimal(CAP) + sum(Decimal(row[1]) for row in SOURCES.values())) * 31 < 5


@pytest.mark.parametrize("code,fields", [
    ("banggood_global", dict(shipToCountry="US", productId="123", title="Earbuds", stock=1,
                             url="https://www.banggood.com/test-p-123.html")),
    ("trendyol_uae", dict(country="AE", id=123, name="Dress", url="https://www.trendyol.ae/test-p-123")),
])
def test_market_price_and_stock(code, fields, monkeypatch):
    sf = get_storefront(code)
    row = dict(**fields, category="Sale", currency=sf.currency, inStock=True, price=60,
               originalPrice=100, discountPercent=40)
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 40)
    assert parse(row, sf)[1].price == 60
    for changes in ({"inStock": False}, {"currency": "TRY"}, {"originalPrice": 0},
                    {"discountPercent": 61}, {"url": row["url"].replace("123", "9")}):
        assert not parse({**row, **changes}, sf)
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 41)
    assert not parse(row, sf)


@pytest.mark.parametrize("code,price,reference", [
    ("modanisa_tr", "2000,00 TL", '<div class="productPriceInfo-campaignText">%40 İNDİRİMLİ 1.200,00 TL</div>'),
    ("modanisa_uae", "60.00 USD", '<div class="productPriceInfo-alternatePrice"><bdi>100.00 USD</bdi></div>'),
])
def test_modanisa_country_stock_currency_discount(code, price, reference, monkeypatch):
    sf = get_storefront(code)
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    url = sf.base_url + "/product.html"
    html = f"""<script>var shipmentCountryId = '{sf.country_id}';</script>
    <meta property="og:title" content="Dress"><meta property="og:url" content="{url}">
    <div class="breadcrumb"><a>Home</a><a>Dresses</a></div>
    <div class="productPriceInfo productPriceInfo--strikeOutFirstPrice" data-product-id="42">
    <span itemprop="availability" content="in_stock"></span>
    <span itemprop="identifier" content="sku:42"></span>
    <meta itemprop="currency" content="{sf.price_currency}">
    <bdi itemprop="price">{price}</bdi>{reference}</div>"""
    label, product = detail(html, sf, url)
    assert label == "Dresses" and product.discount_pct == 40
    for old, new in (("in_stock", "out_of_stock"), (sf.price_currency, "EUR"),
                     ("shipmentCountryId", "other"), ("İNDİRİMLİ", "SEPETTE")):
        if old in html:
            assert not detail(html.replace(old, new), sf, url)
    labels = set()
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 45)
    assert not detail(html, sf, url, labels)
    assert labels == {"Dresses"}


def test_sales_suspended_skips_listing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    monkeypatch.setattr("scraper.stores.shein.turkey_suspended", AsyncMock(return_value=True))
    result = asyncio.run(store.scrape("shein_tr", max_pages_per_category=1, concurrency=1))
    assert result["error"] == "sales_suspended" and not result["products"]

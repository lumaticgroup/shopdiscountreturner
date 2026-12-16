"""
Unit tests for the Shein item → ScrapedProduct mapper. Fixture items mirror
the gbRawData goods shape; refresh them from a `scripts.inspect_page
--storefront shein_tr` key dump when Shein's schema drifts.
"""
from scraper.stores.shein.api import _to_product
from scraper.stores.shein.storefronts import STOREFRONTS

SF_TR = STOREFRONTS["shein_tr"]
SF_UAE = STOREFRONTS["shein_uae"]


def _item(**overrides) -> dict:
    base = {
        "goods_id": "12345678",
        "goods_sn": "sw2207154623331050",
        "goods_name": "Solid Ribbed Knit Crop Tee",
        "goods_url_name": "Solid Ribbed Knit Crop Tee",
        "cat_id": "1738",
        "goods_img": "//img.ltwebstatic.com/images3_pi/2022/07/15/xyz.jpg",
        "brand_name": "SHEIN BASICS",
        "retailPrice": {"amount": "199.00", "amountWithSymbol": "₺199.00"},
        "salePrice": {"amount": "99.50", "amountWithSymbol": "₺99.50"},
        "unit_discount": 50,
    }
    base.update(overrides)
    return base


def test_maps_discounted_item():
    p = _to_product(_item(), SF_TR)
    assert p is not None
    assert p.product_id == "12345678"
    assert p.storefront == "shein_tr"
    assert p.price == 99.50
    assert p.original_price == 199.00
    assert p.discount_pct == 50
    assert p.currency == "TL"
    assert p.brand == "SHEIN BASICS"


def test_uae_storefront_currency():
    assert _to_product(_item(), SF_UAE) is None
    p = _to_product(_item(
        salePrice={"amount": "99.50", "amountWithSymbol": "AED99.50"},
        retailPrice={"amount": "199", "amountWithSymbol": "AED199"},
    ), SF_UAE)
    assert p.storefront == "shein_uae"
    assert p.currency == "AED"


def test_builds_detail_url_from_slug_and_ids():
    p = _to_product(_item(), SF_TR)
    assert p.url == "https://tr.shein.com/Solid-Ribbed-Knit-Crop-Tee-p-12345678-cat-1738.html"


def test_detail_url_without_cat_id():
    p = _to_product(_item(cat_id=None), SF_TR)
    assert p.url == "https://tr.shein.com/Solid-Ribbed-Knit-Crop-Tee-p-12345678.html"


def test_absolutises_protocol_relative_image():
    p = _to_product(_item(), SF_TR)
    assert p.image_url == "https://img.ltwebstatic.com/images3_pi/2022/07/15/xyz.jpg"


def test_missing_image_falls_back_to_none():
    p = _to_product(_item(goods_img=None), SF_TR)
    assert p is not None
    assert p.image_url is None


def test_computes_discount_when_unit_discount_missing():
    p = _to_product(_item(unit_discount=None), SF_TR)
    assert p.discount_pct == 50


def test_rejects_discount_badge_without_two_real_prices():
    # Some payloads carry retail == sale but still flag the markdown.
    p = _to_product(
        _item(retailPrice={"amount": "99.50", "currencyCode": "TRY"}, unit_discount=50), SF_TR,
    )
    assert p is None


def test_drops_undiscounted_item():
    item = _item(
        retailPrice={"amount": "99.50"},
        salePrice={"amount": "99.50"},
        unit_discount=0,
    )
    assert _to_product(item, SF_TR) is None


def test_drops_item_without_id_or_name():
    assert _to_product(_item(goods_id=None, goods_sn=None), SF_TR) is None
    assert _to_product(_item(goods_name=None), SF_TR) is None


def test_shein_rejects_inconsistent_price_or_unavailable_item():
    assert _to_product(_item(stock=0), SF_TR) is None
    assert _to_product(_item(isSoldOut=True), SF_TR) is None
    assert _to_product(_item(goods_url="https://example.org/p-12345678.html"), SF_TR) is None
    assert _to_product(_item(salePrice={"amount": "180", "currencyCode": "TRY"}, unit_discount=90), SF_TR) is None
    assert _to_product(_item(salePrice={"amount": "5", "currencyCode": "AED"}), SF_TR) is None


def test_featured_prices_survive_department_block_without_faking_success(tmp_path, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    import config
    import db
    from scraper.stores import _browser
    from scraper.stores.shein import api, store

    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    db.init_db()
    monkeypatch.setattr("scraper.stores.shein.turkey_suspended", AsyncMock(return_value=False))
    session = AsyncMock()
    session.__aenter__.return_value = session
    session.goto_and_extract.return_value = (SF_TR.base_url + "/", {
        "links": [], "featured": [_item(), _item(goods_id="22", stock=0)],
    })
    monkeypatch.setattr(_browser, "BrowserSession", lambda **kwargs: session)
    fetch = AsyncMock(side_effect=api.RiskChallenged())
    monkeypatch.setattr(api, "fetch_listing", fetch)
    result = asyncio.run(store.scrape(SF_TR.code, max_pages_per_category=1, concurrency=1))
    assert result["error"] == "risk_challenge" and result["products"] == 1
    assert fetch.await_count == 1
    row, = db.top_discounts(SF_TR.code)
    assert row["category_breadcrumb"] == "Featured"
    assert row["price"] == 99.5


def test_legacy_shein_prices_are_labelled_and_not_queued_for_channel(tmp_path, monkeypatch):
    import sqlite3
    import time
    import db
    import config
    from formatters import format_product

    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "db"))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    db.init_db()
    old = _to_product(_item(goods_id="111", salePrice={"amount": "1", "currencyCode": "TRY"}), SF_TR)
    db.upsert_products([old])
    with sqlite3.connect(config.DB_PATH) as conn:
        conn.execute("UPDATE products SET last_seen='2020-01-01T00:00:00+00:00'")
    new = _to_product(_item(goods_id="222"), SF_TR)
    db.upsert_products([new], expirations={"222": int(time.time()) + 3600})
    recent, archived = db.top_discounts(SF_TR.code)
    assert recent["product_id"] == "222"
    assert "قیمت قدیمی" in format_product(archived)
    assert [p["product_id"] for p in db.list_channel_candidates(35)] == ["222"]

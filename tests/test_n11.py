import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

import config
import db
from scraper.stores._http import indirim
from scraper.stores.n11 import store


def catalogue(now, **changes):
    row = dict(id="678169389", kaynak="N11", magazaKodu="N11", name="Shower gel 6 x 450 ml",
               categoryName="Banyo Ürünleri", fiyatKaynagi=None, indirimDurumu="DEVAM",
               url="www.n11.com/urun/shower-gel-83457657?magaza=wellgross",
               guncelFiyat=423.49, yeniFiyat=423.49, eskiFiyat=956.96, originalPrice=990.52,
               durumKontrolTarihi=now.isoformat(), promotionName=None, exstraKampanya=None)
    row.update(changes)
    data = {"path": "/editorun-secimleri/",
            "result": {"serverData": {"veri": {"guncelleme": now.isoformat(), "liste": [row]}}}}
    return '<script id="gatsby-script-loader">window.pageData=' + json.dumps(data) + ';</script>'


@pytest.mark.parametrize("changes", [
    {"url": "https://www.hepsiburada.com/urun/shower-gel-83457657?magaza=wellgross"},
    {"url": "https://www.n11.com/urun/shower-gel-83457657"},
    {"url": "https://www.n11.com/urun/shower-gel-83457657?magaza=a&magaza=b"},
    {"url": "https://www.n11.com/redirect?magaza=wellgross"},
    {"id": "invalid"}, {"fiyatKaynagi": "TY_PLUS"}, {"indirimDurumu": "BILINMIYOR"},
    {"promotionName": "Sepette %50"}, {"exstraKampanya": "Coupon"},
    {"guncelFiyat": 430}, {"originalPrice": 500},
])
def test_n11_excludes_unverifiable_price_or_purchase_context(monkeypatch, changes):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    now = datetime.now(timezone.utc)
    assert not indirim.parse_editor_offers(catalogue(now, **changes), now, market="n11_tr")


def test_n11_retains_seller_listing_identity_and_uses_conservative_reference(monkeypatch):
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    now = datetime.now(timezone.utc)
    html = catalogue(now)
    product, category, expiry = indirim.parse_editor_offers(html, now, market="n11_tr")["678169389"]
    assert (product.currency, product.original_price, product.price, product.discount_pct) == (
        "TRY", 956.96, 423.49, 56)
    assert category == "Banyo Ürünleri" and product.url.endswith("?magaza=wellgross")
    assert expiry > int(now.timestamp())
    assert not indirim.parse_editor_offers(html, now, market="trendyol_tr")
    assert not indirim.parse_editor_offers(html, now, market="hepsiburada_tr")
    assert not indirim.parse_editor_offers(catalogue(now, durumKontrolTarihi=(
        now - timedelta(days=2)).isoformat()), now, market="n11_tr")
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 57)
    assert not indirim.parse_editor_offers(html, now, market="n11_tr")


@pytest.mark.parametrize("dry_run", [True, False])
def test_n11_scrape_persists_only_after_validation(tmp_path, monkeypatch, dry_run):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.sqlite3"))
    monkeypatch.setattr(config, "MIN_DISCOUNT_PCT", 35)
    db.init_db()
    html = catalogue(datetime.now(timezone.utc))
    real_client = httpx.AsyncClient
    monkeypatch.setattr(indirim.httpx, "AsyncClient", lambda **kwargs: real_client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, text=html)), **kwargs))
    sf, = store.storefronts
    result = asyncio.run(store.scrape(sf.code, max_pages_per_category=1, concurrency=1, dry_run=dry_run))
    assert result["products"] == 1 and result["items"] == 1
    assert len(db.top_discounts(sf.code)) == (0 if dry_run else 1)
    if not dry_run:
        product, = db.top_discounts(sf.code)
        assert product["category_breadcrumb"] == "Banyo Ürünleri"
        assert db.set_category_pref(123, sf.code, product["category_id"])
        assert db.search_products(sf.code, "gel", category_id=product["category_id"])
        assert not db.get_category_pref(456, sf.code)
